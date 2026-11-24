from collections import deque
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import threading
import time

from flask import Flask, jsonify, render_template, request
import joblib
import numpy as np

# Project root is parent of dashboard directory
BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "events.db"
MODELS_DIR = BASE_DIR / "models"
TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Re-use existing core modules without breaking src
from src.alerts import AlertController
from src.diagnostics import Debouncer, analyze_audio
from src.doa import delay_and_sum, estimate_doa
from src.monitor import init_db, log_event

logger = logging.getLogger("machine_whisperer_dashboard")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

app = Flask(
    __name__,
    template_folder=str(TEMPLATE_DIR),
    static_folder=str(STATIC_DIR),
    static_url_path="/static",
)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

# Global runtime state
state_lock = threading.Lock()
stop_event = threading.Event()

current_mode = "demo"  # default to demo so dashboard is immediately interactive
active_channels = 1
sample_rate = 16000
clip_seconds = 2.0
latest_doa: float | None = None
latest_spectrum: list[float] = [0.0] * 32

alerts = AlertController()

# Known / sensible default angles for models if not present in bundle
DEFAULT_ANGLES = {
    "fan_id_00": -45.0,
    "test_room": -30.0,
    "pump_id_00": 45.0,
}

machines: list[dict] = []


def discover_and_load_models():
    """Discover all *_lof.joblib models in models/ and initialize runtime state."""
    global machines
    machines = []
    model_paths = sorted(MODELS_DIR.glob("*_lof.joblib"))
    if not model_paths:
        logger.warning(f"No *_lof.joblib models found in {MODELS_DIR}")
        return

    for path in model_paths:
        try:
            bundle = joblib.load(path)
            machine_name = bundle.get("machine_name", path.stem.replace("_lof", ""))
            stored_angle = bundle.get("angle_deg")
            angle = float(stored_angle if stored_angle is not None else DEFAULT_ANGLES.get(machine_name, 0.0))
            threshold = float(bundle.get("threshold", 0.0))

            machines.append(
                {
                    "id": machine_name,
                    "name": machine_name,
                    "path": str(path.relative_to(BASE_DIR)),
                    "angle": angle,
                    "bundle": bundle,
                    "threshold": threshold,
                    "debouncer": Debouncer(window=5, trigger=3),
                    "last_alarm": False,
                    "health": 97,
                    "fault": "NORMAL",
                    "score": round(threshold - 0.35, 4),
                    "is_abnormal": False,
                    "alarm": False,
                    "demo_fault": "normal",
                    "live_doa": angle,
                }
            )
            logger.info(f"Loaded machine model '{machine_name}' (angle={angle:+.1f} deg, thresh={threshold:.4f})")
        except Exception as e:
            logger.error(f"Failed to load model {path}: {e}")


def compute_spectrum_bins(audio_1d: np.ndarray, num_bins: int = 32) -> list[float]:
    """Compute 32-bin log-scaled normalized FFT spectrum from 1D audio."""
    if len(audio_1d) < 256:
        return [0.0] * num_bins

    # Real FFT
    fft_vals = np.abs(np.fft.rfft(audio_1d))
    n_freqs = len(fft_vals)
    if n_freqs <= num_bins:
        return [0.0] * num_bins

    # 32 log-spaced bin edges from 20 Hz to Nyquist
    edges = np.logspace(np.log10(1), np.log10(n_freqs - 1), num_bins + 1).astype(int)
    edges = np.maximum.accumulate(edges)

    raw_bins = []
    for i in range(num_bins):
        s_idx = edges[i]
        e_idx = max(edges[i + 1], s_idx + 1)
        raw_bins.append(float(np.mean(fft_vals[s_idx:e_idx])))

    max_val = max(raw_bins) if raw_bins else 1e-6
    if max_val > 1e-6:
        # Scale logarithmically to [0.0, 1.0]
        norm = [
            float(np.clip((20 * np.log10(b / max_val + 1e-9) + 60.0) / 60.0, 0.0, 1.0))
            for b in raw_bins
        ]
    else:
        norm = [0.0] * num_bins
    return norm


def generate_simulated_spectrum(active_fault: str | None = None) -> list[float]:
    """Generate realistic fluctuating 32-bin industrial acoustic spectrum."""
    # Base realistic industrial noise curve: higher at low freqs, smoothly decaying
    freq_decay = np.linspace(0.68, 0.12, 32)
    # Add gentle mechanical rumble at 50/100 Hz (bins 1-4)
    rumble = np.array([0.15, 0.22, 0.18, 0.12] + [0.0] * 28)
    # Baseline with slight random jitter
    jitter = np.random.uniform(-0.025, 0.025, size=32)
    spectrum = freq_decay + rumble + jitter

    # Fault-specific spectral signatures
    if active_fault == "imbalance":
        # 1x rotational harmonic peak in low frequencies (bins 2-4)
        spectrum[2] += 0.38
        spectrum[3] += 0.32
    elif active_fault == "misalignment":
        # 2x and 3x rotational harmonics (bins 4, 6, 8)
        spectrum[4] += 0.32
        spectrum[6] += 0.28
        spectrum[8] += 0.22
    elif active_fault == "bearing_wear":
        # High-frequency ultrasonic/acoustic hash (bins 20-30, ~4-12 kHz)
        for b in range(20, 31):
            spectrum[b] += np.random.uniform(0.20, 0.42)
    elif active_fault == "cavitation":
        # Broad mid-to-high frequency turbulent cavitation roar (bins 12-28)
        spectrum[12:28] += np.random.uniform(0.18, 0.32, size=16)

    return [float(np.clip(val, 0.03, 1.0)) for val in spectrum]


def run_live_tick():
    """Acquire 2-second clip from physical microphone and evaluate all machines."""
    global latest_doa, latest_spectrum, active_channels
    import sounddevice as sd

    try:
        audio = sd.rec(
            int(clip_seconds * sample_rate),
            samplerate=sample_rate,
            channels=active_channels,
            dtype="float32",
        )
        sd.wait()
    except Exception as e:
        logger.warning(f"Live microphone capture failed: {e}. Waiting before retry...")
        time.sleep(1.0)
        return

    dominant_angle = None
    if active_channels >= 2:
        try:
            dominant_angle, _ = estimate_doa(audio[:, 0], audio[:, 1], sr=sample_rate)
        except Exception as e:
            logger.warning(f"DOA estimation error: {e}")

    spectrum_bins = compute_spectrum_bins(audio[:, 0], num_bins=32)

    with state_lock:
        latest_doa = dominant_angle
        latest_spectrum = spectrum_bins

        for m in machines:
            try:
                sig = (
                    delay_and_sum(audio[:, 0], audio[:, 1], sr=sample_rate, angle_deg=m["angle"])
                    if active_channels >= 2
                    else audio[:, 0]
                )
                res = analyze_audio(sig, sample_rate, m["bundle"])

                alarm = m["debouncer"].update(res["is_abnormal"])

                m["health"] = int(res["health"])
                m["fault"] = str(res["fault"]).upper()
                m["score"] = float(res["score"])
                m["is_abnormal"] = bool(res["is_abnormal"])
                m["alarm"] = bool(alarm)
                m["live_doa"] = dominant_angle if dominant_angle is not None else m["angle"]

                # Trigger alert controller only on alarm transition
                if alarm != m["last_alarm"]:
                    alerts.set_alarm(m["name"], alarm)
                    m["last_alarm"] = alarm

                # Log active alarm
                if alarm:
                    log_event(
                        machine=m["name"],
                        health=m["health"],
                        fault=m["fault"],
                        score=m["score"],
                        alarm=True,
                        angle_deg=m["live_doa"],
                        db_path=DB_PATH,
                    )
            except Exception as e:
                logger.error(f"Inference error on machine {m['name']}: {e}")


def run_demo_tick():
    """Generate simulated realistic industrial telemetry for all machines."""
    global latest_doa, latest_spectrum

    time.sleep(1.0)

    active_fault_seen = None
    with state_lock:
        for m in machines:
            target_fault = m.get("demo_fault", "normal")
            thresh = m["threshold"]

            if target_fault == "normal":
                is_abnormal = False
                health = int(np.clip(np.random.normal(96.5, 1.2), 91, 100))
                score = float(thresh - np.random.uniform(0.28, 0.42))
                fault = "NORMAL"
                doa = float(m["angle"] + np.random.normal(0, 0.4))
            elif target_fault == "imbalance":
                is_abnormal = True
                health = int(np.clip(np.random.normal(38.0, 2.5), 18, 52))
                score = float(thresh + np.random.uniform(1.8, 2.5))
                fault = "IMBALANCE"
                doa = float(m["angle"] + np.random.normal(0, 0.6))
                active_fault_seen = "imbalance"
            elif target_fault == "misalignment":
                is_abnormal = True
                health = int(np.clip(np.random.normal(42.0, 2.8), 22, 56))
                score = float(thresh + np.random.uniform(1.4, 2.1))
                fault = "MISALIGNMENT"
                doa = float(m["angle"] + np.random.normal(0, 0.6))
                active_fault_seen = "misalignment"
            elif target_fault == "bearing_wear":
                is_abnormal = True
                health = int(np.clip(np.random.normal(26.0, 3.2), 12, 44))
                score = float(thresh + np.random.uniform(2.6, 3.8))
                fault = "BEARING_WEAR"
                doa = float(m["angle"] + np.random.normal(0, 0.6))
                active_fault_seen = "bearing_wear"
            elif target_fault == "cavitation":
                is_abnormal = True
                health = int(np.clip(np.random.normal(31.0, 3.0), 16, 48))
                score = float(thresh + np.random.uniform(2.2, 3.2))
                fault = "CAVITATION"
                doa = float(m["angle"] + np.random.normal(0, 0.6))
                active_fault_seen = "cavitation"
            else:
                is_abnormal = False
                health = 95
                score = thresh - 0.3
                fault = "NORMAL"
                doa = m["angle"]

            alarm = m["debouncer"].update(is_abnormal)

            m["health"] = health
            m["fault"] = fault
            m["score"] = round(score, 4)
            m["is_abnormal"] = is_abnormal
            m["alarm"] = bool(alarm)
            m["live_doa"] = round(doa, 1)

            # Trigger alert controller only on alarm transition
            if alarm != m["last_alarm"]:
                alerts.set_alarm(m["name"], alarm)
                m["last_alarm"] = alarm

            # Log active alarms
            if alarm:
                log_event(
                    machine=m["name"],
                    health=m["health"],
                    fault=m["fault"],
                    score=m["score"],
                    alarm=True,
                    angle_deg=m["live_doa"],
                    db_path=DB_PATH,
                )

        # Update global spectrum and dominant DOA
        latest_spectrum = generate_simulated_spectrum(active_fault_seen)

        # Find first machine in alarm or abnormal for directional needle
        alarmed_machines = [m for m in machines if m["alarm"] or m["is_abnormal"]]
        if alarmed_machines:
            latest_doa = alarmed_machines[0]["live_doa"]
        elif machines:
            latest_doa = float(machines[0]["angle"] + np.random.normal(0, 0.5))


def background_telemetry_loop():
    """Background daemon thread running live or demo telemetry."""
    logger.info("Starting background telemetry worker thread...")
    while not stop_event.is_set():
        try:
            if current_mode == "live":
                run_live_tick()
            else:
                run_demo_tick()
        except Exception as e:
            logger.error(f"Error in telemetry loop: {e}", exc_info=True)
            time.sleep(1.0)


# ==========================================
# FLASK ROUTES & API
# ==========================================

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status", methods=["GET"])
def get_status():
    """Returns current telemetry status, machines, spectrum, and DOA."""
    with state_lock:
        machine_status = []
        for m in machines:
            # 5-segment debouncer history
            raw_hist = list(m["debouncer"].history)
            padded_hist = [False] * (5 - len(raw_hist)) + [bool(x) for x in raw_hist]

            machine_status.append(
                {
                    "id": m["id"],
                    "name": m["name"],
                    "enrolled_angle": m["angle"],
                    "health": m["health"],
                    "fault": m["fault"],
                    "score": m["score"],
                    "threshold": m["threshold"],
                    "is_abnormal": m["is_abnormal"],
                    "alarm": m["alarm"],
                    "debouncer_history": padded_hist,
                    "live_doa": m.get("live_doa"),
                    "demo_fault": m.get("demo_fault", "normal"),
                }
            )

        response = {
            "mode": current_mode,
            "channels": active_channels,
            "sample_rate": sample_rate,
            "live_doa": latest_doa,
            "spectrum": latest_spectrum,
            "machines": machine_status,
        }
    return jsonify(response)


@app.route("/api/events", methods=["GET"])
def get_events():
    """Return 25 most recent alarm rows from data/events.db (newest first)."""
    init_db(DB_PATH)
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, timestamp, machine, health, fault, score, angle_deg, alarm
                FROM events
                ORDER BY id DESC
                LIMIT 25
                """
            ).fetchall()
            return jsonify([dict(r) for r in rows])
    except Exception as e:
        logger.error(f"Failed to query events: {e}")
        return jsonify([])


@app.route("/api/mode", methods=["POST"])
def set_mode():
    """Toggle or set mode between 'live' and 'demo'."""
    global current_mode, active_channels
    data = request.get_json(silent=True) or {}
    req_mode = data.get("mode")

    with state_lock:
        if req_mode in ("live", "demo"):
            current_mode = req_mode
        else:
            current_mode = "demo" if current_mode == "live" else "live"

        if "channels" in data and data["channels"] in (1, 2):
            active_channels = int(data["channels"])

    logger.info(f"Switched mode to '{current_mode}' (channels={active_channels})")
    return jsonify({"status": "ok", "mode": current_mode, "channels": active_channels})


@app.route("/api/demo/trigger", methods=["POST"])
def trigger_demo_fault():
    """Inject a simulated fault into a specific machine."""
    data = request.get_json(silent=True) or {}
    machine_id = data.get("machine")
    fault = data.get("fault", "normal").lower()

    valid_faults = {"imbalance", "misalignment", "bearing_wear", "cavitation", "normal"}
    if fault not in valid_faults:
        return jsonify({"status": "error", "message": f"Invalid fault '{fault}'. Valid: {list(valid_faults)}"}), 400

    with state_lock:
        matched = False
        for m in machines:
            if m["id"] == machine_id or m["name"] == machine_id:
                m["demo_fault"] = fault
                matched = True
                logger.info(f"Injected demo fault '{fault}' on machine '{m['name']}'")
                break

        if not matched:
            return jsonify({"status": "error", "message": f"Machine '{machine_id}' not found"}), 404

    return jsonify({"status": "ok", "machine": machine_id, "fault": fault})


@app.route("/api/events/clear", methods=["POST"])
def clear_events():
    """Clear all records from the SQLite events table."""
    init_db(DB_PATH)
    try:
        with sqlite3.connect(DB_PATH) as conn:
            conn.execute("DELETE FROM events")
            conn.commit()
        logger.info("Cleared events table in SQLite")
        return jsonify({"status": "ok", "message": "Events cleared"})
    except Exception as e:
        logger.error(f"Failed to clear events: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


def initialize_app():
    """Ensure database and machine models are loaded and worker started."""
    init_db(DB_PATH)
    discover_and_load_models()

    # Start background telemetry thread
    worker = threading.Thread(target=background_telemetry_loop, daemon=True, name="TelemetryWorker")
    worker.start()


initialize_app()

if __name__ == "__main__":
    print("Starting Machine Whisperer Dashboard on http://0.0.0.0:5000")
    try:
        app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
    finally:
        stop_event.set()
        alerts.cleanup()
