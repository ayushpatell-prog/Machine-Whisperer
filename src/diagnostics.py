from collections import deque
import numpy as np

from src.features import array_to_features, is_speech_like

# Feature indices from src/features.py:
# 0:rms, 1:crest, 2:kurt, 3:flatness, 4:centroid,
# 5:b1, 6:b2, 7:b3, 8:b4(4-12kHz), 9:h1, 10:h2, 11:h3, 12:h2/h1, 13:h3/h1, 14:env_peak


def compute_health(score: float, threshold: float) -> int:
    """Map anomaly score to a 0-100 health score (70-100 normal, <70 abnormal)."""
    diff = score - threshold
    if diff <= 0:
        health = 70.0 + 30.0 * (1.0 - np.exp(3.0 * diff))
    else:
        health = 70.0 * np.exp(-1.5 * diff)
    return int(np.clip(round(health), 0, 100))


def classify_fault(z_means: np.ndarray) -> str:
    """Physics-based fault typing using normal-referenced feature deviations."""
    scores = {
        "imbalance": float(z_means[9]),  # 1x harmonic rise
        "misalignment": float(0.5 * (z_means[12] + z_means[13])),  # 2x/1x & 3x/1x ratios
        "bearing_wear": float((z_means[14] + z_means[2] + z_means[1] + z_means[8]) / 4.0),  # env, kurt, crest, 4-12kHz
        "cavitation": float((z_means[8] + z_means[3] + z_means[2]) / 3.0),  # 4-12kHz, flatness, kurt
    }
    best_fault, best_val = max(scores.items(), key=lambda kv: kv[1])
    return best_fault if best_val > 1.0 else "generic_abnormal"


class Debouncer:
    """Fires an alarm only when at least `trigger` of the last `window` clips are abnormal."""

    def __init__(self, window: int = 5, trigger: int = 3):
        self.history = deque(maxlen=window)
        self.trigger = trigger

    def update(self, is_abnormal: bool) -> bool:
        self.history.append(1 if is_abnormal else 0)
        return sum(self.history) >= self.trigger


def analyze_audio(y: np.ndarray, sr: int, bundle: dict) -> dict:
    """Run feature extraction, LOF anomaly scoring, health score, and physics fault typing."""
    threshold = float(bundle["threshold"])

    # Block human-speech chunks before anomaly scoring so voices do not trigger alarms
    if is_speech_like(y, sr=sr):
        return {
            "score": 0.0,
            "threshold": threshold,
            "is_abnormal": False,
            "is_voice": True,
            "health": 100,
            "fault": "voice_ignored",
        }

    feats = array_to_features(y, sr=sr, ignore_speech=True)
    if len(feats) == 0:
        raise ValueError("Audio clip is too short or consisted entirely of filtered speech.")

    log_cols = bundle["log_cols"]
    X_log = feats.copy()
    X_log[:, log_cols] = np.log(np.maximum(X_log[:, log_cols], 0.0) + 1e-12)

    clip_vec = np.hstack([X_log.mean(axis=0), X_log.std(axis=0)]).reshape(1, -1)
    clip_s = bundle["scaler"].transform(clip_vec)

    score = float(-bundle["model"].decision_function(clip_s)[0])
    is_abnormal = score > threshold
    health = compute_health(score, threshold)
    fault = classify_fault(clip_s[0, :15]) if is_abnormal else "normal"

    return {
        "score": score,
        "threshold": threshold,
        "is_abnormal": is_abnormal,
        "is_voice": False,
        "health": health,
        "fault": fault,
    }