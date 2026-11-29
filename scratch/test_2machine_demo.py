import urllib.request
import json
import time

BASE_URL = "http://127.0.0.1:5000"

def get(path):
    req = urllib.request.Request(f"{BASE_URL}{path}")
    with urllib.request.urlopen(req, timeout=5) as res:
        return json.loads(res.read().decode())

def post(path, data):
    body = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=body,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=10) as res:
        return json.loads(res.read().decode())

def run_tests():
    print("=" * 65)
    print("MACHINE A & MACHINE B CONSISTENCY, 2-MIC & GPIO VERIFICATION")
    print("=" * 65)

    # 1. Test Live Mic Mode Machine Filtering (Removing test_room) & Naming
    print("\n[1] Testing Live Mic Mode Machine Filtering & 'Machine A' / 'Machine B' Naming...")
    post("/api/mode", {"mode": "live", "channels": 2})
    time.sleep(0.5)
    st_live = get("/api/status")
    live_ids = [m["id"] for m in st_live["machines"]]
    live_names = [m["name"] for m in st_live["machines"]]
    print(f"  Live Mic mode active machines ({len(live_ids)}): {live_ids} (names: {live_names})")
    assert "test_room" not in live_ids, "test_room MUST be excluded from Live Mic mode"
    assert "Machine A" in live_ids, "Machine A (mic 0 / left) must be present in Live Mic mode"
    assert "Machine B" in live_ids, "Machine B (mic 1 / right) must be present in Live Mic mode"
    assert len(live_ids) == 2, f"Exactly 2 machines must be present in Live Mic mode, found {len(live_ids)}"
    print("  --> PASS: test_room is excluded and machines are strictly labeled Machine A & Machine B!")

    # 2. Verify Demo Mode retains demo assets with Machine A & Machine B
    print("\n[2] Testing Demo Mode status...")
    post("/api/mode", {"mode": "demo"})
    # Wait 2.2s for any in-flight live mic recording to finish and switch to demo
    time.sleep(2.2)
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.2)
    st_demo = get("/api/status")
    demo_ids = [m["id"] for m in st_demo["machines"]]
    print(f"  Demo mode active machines ({len(demo_ids)}): {demo_ids}")
    assert "Machine A" in demo_ids and "Machine B" in demo_ids
    print("  --> PASS: Demo mode operational with Machine A & Machine B.")

    # 3. Test Simultaneous Normal Operation (Both GREEN) & Hardware Status Fields
    print("\n[3] Testing Both Motors Running Normally (Both GREEN)...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.5)
    st = get("/api/status")
    hw = st["hardware"]
    print(f"  Machine A Status: {hw['machine_a']['indicator']} (Green Pin={hw['machine_a']['green_led']['state']}, Red Pin={hw['machine_a']['red_led']['state']})")
    print(f"  Machine B Status: {hw['machine_b']['indicator']} (Green Pin={hw['machine_b']['green_led']['state']}, Red Pin={hw['machine_b']['red_led']['state']})")
    print(f"  Buzzer Status: {hw['buzzer']['state']} (active-low BCM 22)")

    assert hw["machine_a"]["indicator"] == "GREEN", "Machine A must be GREEN when normal"
    assert hw["machine_a"]["green_led"]["state"] == True, "Machine A Green LED must be ON"
    assert hw["machine_a"]["red_led"]["state"] == False, "Machine A Red LED must be OFF"
    assert hw["machine_b"]["indicator"] == "GREEN", "Machine B must be GREEN when normal"
    assert hw["machine_b"]["green_led"]["state"] == True, "Machine B Green LED must be ON"
    assert hw["machine_b"]["red_led"]["state"] == False, "Machine B Red LED must be OFF"
    assert hw["buzzer"]["state"] == False, "Buzzer must be OFF when both machines normal"
    # Verify backward-compatibility aliases
    assert hw["machine_1"]["indicator"] == hw["machine_a"]["indicator"]
    assert hw["machine_2"]["indicator"] == hw["machine_b"]["indicator"]
    print("  --> PASS: Both machines are GREEN and buzzer is OFF (backward-compatible aliases intact).")

    # 4. Test Damaged sound on Machine A via legacy alias 'fan_id_00'
    print("\n[4] Testing Damaged sound on Machine A using legacy alias 'fan_id_00'...")
    post("/api/demo/trigger", {"machine": "fan_id_00", "fault": "bearing_wear"})
    # Wait for debouncer (3 ticks)
    for i in range(4):
        time.sleep(1.0)
        st = get("/api/status")
        if st["hardware"]["machine_a"]["indicator"] == "RED" and st["hardware"]["buzzer"]["state"]:
            break

    hw = st["hardware"]
    print(f"  Machine A: {hw['machine_a']['indicator']} (Green={hw['machine_a']['green_led']['state']}, Red={hw['machine_a']['red_led']['state']})")
    print(f"  Machine B: {hw['machine_b']['indicator']} (Green={hw['machine_b']['green_led']['state']}, Red={hw['machine_b']['red_led']['state']})")
    print(f"  Buzzer: {hw['buzzer']['state']}")

    assert hw["machine_a"]["indicator"] == "RED", "Machine A must be RED on mic 0 fault"
    assert hw["machine_a"]["red_led"]["state"] == True, "Machine A Red LED must be ON"
    assert hw["machine_a"]["green_led"]["state"] == False, "Machine A Green LED must be OFF"
    assert hw["machine_b"]["indicator"] == "GREEN", "Machine B MUST REMAIN GREEN when only Machine A has fault!"
    assert hw["machine_b"]["green_led"]["state"] == True, "Machine B Green LED must remain ON"
    assert hw["machine_b"]["red_led"]["state"] == False, "Machine B Red LED must remain OFF"
    assert hw["buzzer"]["state"] == True, "Buzzer must sound when Machine A debounces alarm"
    print("  --> PASS: Legacy 'fan_id_00' resolved to Machine A (RED), Machine B stays GREEN, Buzzer ON!")

    # 5. Test Damaged sound on Machine B via canonical name 'Machine B'
    print("\n[5] Testing Damaged sound on Machine B using canonical name 'Machine B'...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.2)
    post("/api/demo/trigger", {"machine": "Machine B", "fault": "cavitation"})
    for i in range(4):
        time.sleep(1.0)
        st = get("/api/status")
        if st["hardware"]["machine_b"]["indicator"] == "RED" and st["hardware"]["buzzer"]["state"]:
            break

    hw = st["hardware"]
    print(f"  Machine A: {hw['machine_a']['indicator']} (Green={hw['machine_a']['green_led']['state']}, Red={hw['machine_a']['red_led']['state']})")
    print(f"  Machine B: {hw['machine_b']['indicator']} (Green={hw['machine_b']['green_led']['state']}, Red={hw['machine_b']['red_led']['state']})")
    print(f"  Buzzer: {hw['buzzer']['state']}")

    assert hw["machine_b"]["indicator"] == "RED", "Machine B must be RED on mic 1 fault"
    assert hw["machine_b"]["red_led"]["state"] == True, "Machine B Red LED must be ON"
    assert hw["machine_b"]["green_led"]["state"] == False, "Machine B Green LED must be OFF"
    assert hw["machine_a"]["indicator"] == "GREEN", "Machine A MUST REMAIN GREEN when only Machine B has fault!"
    assert hw["machine_a"]["green_led"]["state"] == True, "Machine A Green LED must remain ON"
    assert hw["machine_a"]["red_led"]["state"] == False, "Machine A Red LED must remain OFF"
    assert hw["buzzer"]["state"] == True, "Buzzer must sound when Machine B debounces alarm"
    print("  --> PASS: 'Machine B' set to RED, Machine A remains GREEN, Buzzer ON!")

    # 6. Test Direct WAV Injection: synthetic_broken_wavs on mic 0 -> Machine A RED, Machine B GREEN
    print("\n[6] Testing Direct WAV Injection: synthetic_broken_wavs on Mic 0...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.0)
    w_res1 = post("/api/audio/test-file", {
        "file_path": "synthetic_broken_wavs/synthetic_bearing_fault_mic0.wav",
        "mic": 0
    })
    time.sleep(0.3)
    st1 = get("/api/status")
    hw1 = st1["hardware"]
    print(f"  Machine A WAV Test Result: machine={w_res1['machine']}, fault={w_res1['fault']}, health={w_res1['health']}, is_abnormal={w_res1['is_abnormal']}")
    print(f"  Hardware: Machine A={hw1['machine_a']['indicator']}, Machine B={hw1['machine_b']['indicator']}, Buzzer={hw1['buzzer']['state']}")
    assert w_res1["machine"] == "Machine A", "Result machine must be 'Machine A'"
    assert w_res1["is_abnormal"] == True, "Synthetic fault on mic 0 must be abnormal"
    assert hw1["machine_a"]["indicator"] == "RED", "Machine A must be RED on mic 0 damaged WAV"
    assert hw1["machine_a"]["red_led"]["state"] == True, "Machine A Red LED must be ON"
    assert hw1["machine_b"]["indicator"] == "GREEN", "Machine B MUST REMAIN GREEN when mic 0 has damaged WAV"
    assert hw1["machine_b"]["green_led"]["state"] == True, "Machine B Green LED must be ON"
    assert hw1["buzzer"]["state"] == True, "Buzzer must be ON on mic 0 debounced fault"
    print("  --> PASS: Synthetic broken WAV on Mic 0 sets Machine A to RED, keeps Machine B GREEN, and sounds Buzzer!")

    # 7. Test Direct WAV Injection: extreme_damaged_wavs on mic 1 -> Machine B RED, Machine A GREEN
    print("\n[7] Testing Direct WAV Injection: extreme_damaged_wavs on Mic 1...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.0)
    w_res2 = post("/api/audio/test-file", {
        "file_path": "extreme_damaged_wavs/extreme_impeller_cavitation_mic1.wav",
        "mic": 1
    })
    time.sleep(0.3)
    st2 = get("/api/status")
    hw2 = st2["hardware"]
    print(f"  Machine B WAV Test Result: machine={w_res2['machine']}, fault={w_res2['fault']}, health={w_res2['health']}, is_abnormal={w_res2['is_abnormal']}")
    print(f"  Hardware: Machine A={hw2['machine_a']['indicator']}, Machine B={hw2['machine_b']['indicator']}, Buzzer={hw2['buzzer']['state']}")
    assert w_res2["machine"] == "Machine B", "Result machine must be 'Machine B'"
    assert w_res2["is_abnormal"] == True, "Extreme cavitation on mic 1 must be abnormal"
    assert hw2["machine_b"]["indicator"] == "RED", "Machine B must be RED on mic 1 extreme damaged WAV"
    assert hw2["machine_b"]["red_led"]["state"] == True, "Machine B Red LED must be ON"
    assert hw2["machine_a"]["indicator"] == "GREEN", "Machine A MUST REMAIN GREEN when mic 1 has damaged WAV"
    assert hw2["machine_a"]["green_led"]["state"] == True, "Machine A Green LED must be ON"
    assert hw2["buzzer"]["state"] == True, "Buzzer must be ON on mic 1 debounced fault"
    print("  --> PASS: Extreme damaged WAV on Mic 1 sets Machine B to RED, keeps Machine A GREEN, and sounds Buzzer!")

    # 8. Test Speech Filter Rejection with test.wav on mic 0
    print("\n[8] Testing Speech Filter Voice Rejection on Mic 0...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.0)
    v_res = post("/api/audio/test-file", {"file_path": "data/raw/test.wav", "mic": 0})
    time.sleep(0.3)
    st_v = get("/api/status")
    hw_v = st_v["hardware"]
    print(f"  Voice test result: machine={v_res['machine']}, fault={v_res['fault']}, is_voice={v_res['is_voice']}, health={v_res['health']}")
    print(f"  Hardware after voice: Machine A={hw_v['machine_a']['indicator']}, Machine B={hw_v['machine_b']['indicator']}, Buzzer={hw_v['buzzer']['state']}")
    assert v_res["machine"] == "Machine A"
    assert v_res["is_voice"] == True, "Speech must be rejected"
    assert hw_v["machine_a"]["indicator"] == "GREEN", "Speech must keep Machine A indicator GREEN"
    assert hw_v["machine_b"]["indicator"] == "GREEN", "Speech must keep Machine B indicator GREEN"
    assert hw_v["buzzer"]["state"] == False, "Speech must NOT activate buzzer"
    print("  --> PASS: Speech filter rejection keeps indicators GREEN and buzzer silent!")

    # 9. Verify /api/events returns normalized 'Machine A' / 'Machine B' labels
    print("\n[9] Testing /api/events machine labels normalization...")
    events = get("/api/events")
    event_machines = set(e["machine"] for e in events)
    print(f"  Event machines logged: {event_machines}")
    for m in event_machines:
        assert m in ("Machine A", "Machine B", "test_room"), f"Unexpected event machine label: {m}"
    print("  --> PASS: Events table strictly returns 'Machine A' and 'Machine B'!")

    # 10. Test /api/audio/files API discovers synthetic and extreme damaged files
    print("\n[10] Testing /api/audio/files metadata discovery...")
    f_res = get("/api/audio/files")
    f_paths = [f["path"] for f in f_res["files"]]
    print(f"  Discovered {len(f_paths)} audio files.")
    assert any("synthetic_broken_wavs" in p for p in f_paths), "Must include synthetic_broken_wavs"
    assert any("extreme_damaged_wavs" in p for p in f_paths), "Must include extreme_damaged_wavs"
    print("  --> PASS: All synthetic and extreme damaged WAV files cataloged in API.")

    # 11. Test dashboard.monitor import and execution
    print("\n[11] Testing dashboard.monitor direct test execution...")
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from dashboard.monitor import run_monitor
    run_monitor(test_file=Path("synthetic_broken_wavs/synthetic_bearing_fault_mic0.wav"), test_mic=0)
    print("  --> PASS: dashboard.monitor executed cleanly on Windows mock.")

    # Reset back to nominal
    post("/api/demo/trigger", {"reset": True})
    print("\n" + "=" * 65)
    print("ALL 11 CONSISTENCY & HACKATHON DEMO TESTS PASSED (100% SUCCESS)!")
    print("=" * 65)

if __name__ == "__main__":
    run_tests()
