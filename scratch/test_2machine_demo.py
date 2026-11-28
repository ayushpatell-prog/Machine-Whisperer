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
    print("2-MACHINE, 2-MIC HACKATHON DEMO & LIVE MIC FILTER VERIFICATION")
    print("=" * 65)

    # 1. Test Live Mic Mode excludes test_room
    print("\n[1] Testing Live Mic Mode Machine Filtering (Removing test_room)...")
    post("/api/mode", {"mode": "live", "channels": 2})
    time.sleep(0.5)
    st_live = get("/api/status")
    live_ids = [m["id"] for m in st_live["machines"]]
    print(f"  Live Mic mode active machines ({len(live_ids)}): {live_ids}")
    assert "test_room" not in live_ids, "test_room MUST be excluded from Live Mic mode"
    assert "fan_id_00" in live_ids, "Machine 1 (fan_id_00 / mic 0) must be present"
    assert "pump_id_00" in live_ids, "Machine 2 (pump_id_00 / mic 1) must be present"
    assert len(live_ids) == 2, f"Exactly 2 machines must be present in Live Mic mode, found {len(live_ids)}"
    print("  --> PASS: test_room is successfully excluded during Live Mic mode! Only 2 machines tracked.")

    # 2. Verify Demo Mode retains demo assets
    print("\n[2] Testing Demo Mode status...")
    post("/api/mode", {"mode": "demo"})
    # Wait 2.2s for any in-flight live mic recording to finish and switch to demo
    time.sleep(2.2)
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.2)
    st_demo = get("/api/status")
    demo_ids = [m["id"] for m in st_demo["machines"]]
    print(f"  Demo mode active machines ({len(demo_ids)}): {demo_ids}")
    assert "fan_id_00" in demo_ids and "pump_id_00" in demo_ids
    print("  --> PASS: Demo mode operational.")

    # 3. Test Simultaneous Normal Operation (Both GREEN)
    print("\n[3] Testing Both Motors Running Normally (Both GREEN)...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.5)
    st = get("/api/status")
    hw = st["hardware"]
    print(f"  Machine 1 Status: {hw['machine_1']['indicator']} (Green Pin={hw['machine_1']['green_led']['state']}, Red Pin={hw['machine_1']['red_led']['state']})")
    print(f"  Machine 2 Status: {hw['machine_2']['indicator']} (Green Pin={hw['machine_2']['green_led']['state']}, Red Pin={hw['machine_2']['red_led']['state']})")
    print(f"  Buzzer Status: {hw['buzzer']['state']} (active-low BCM 22)")

    assert hw["machine_1"]["indicator"] == "GREEN", "Machine 1 must be GREEN when normal"
    assert hw["machine_1"]["green_led"]["state"] == True, "Machine 1 Green LED must be ON"
    assert hw["machine_1"]["red_led"]["state"] == False, "Machine 1 Red LED must be OFF"
    assert hw["machine_2"]["indicator"] == "GREEN", "Machine 2 must be GREEN when normal"
    assert hw["machine_2"]["green_led"]["state"] == True, "Machine 2 Green LED must be ON"
    assert hw["machine_2"]["red_led"]["state"] == False, "Machine 2 Red LED must be OFF"
    assert hw["buzzer"]["state"] == False, "Buzzer must be OFF when both machines normal"
    print("  --> PASS: Both machines are GREEN and buzzer is OFF.")

    # 4. Test Damaged sound on mic 0 (Machine 1) -> M1 RED, M2 GREEN, Buzzer ON
    print("\n[4] Testing Damaged sound on mic 0 (Machine 1)...")
    post("/api/demo/trigger", {"machine": "fan_id_00", "fault": "bearing_wear"})
    # Wait for debouncer (3 ticks)
    for i in range(4):
        time.sleep(1.0)
        st = get("/api/status")
        if st["hardware"]["machine_1"]["indicator"] == "RED" and st["hardware"]["buzzer"]["state"]:
            break

    hw = st["hardware"]
    print(f"  Machine 1: {hw['machine_1']['indicator']} (Green={hw['machine_1']['green_led']['state']}, Red={hw['machine_1']['red_led']['state']})")
    print(f"  Machine 2: {hw['machine_2']['indicator']} (Green={hw['machine_2']['green_led']['state']}, Red={hw['machine_2']['red_led']['state']})")
    print(f"  Buzzer: {hw['buzzer']['state']}")

    assert hw["machine_1"]["indicator"] == "RED", "Machine 1 must be RED on mic 0 fault"
    assert hw["machine_1"]["red_led"]["state"] == True, "Machine 1 Red LED must be ON"
    assert hw["machine_1"]["green_led"]["state"] == False, "Machine 1 Green LED must be OFF"
    assert hw["machine_2"]["indicator"] == "GREEN", "Machine 2 MUST REMAIN GREEN when only M1 has fault!"
    assert hw["machine_2"]["green_led"]["state"] == True, "Machine 2 Green LED must remain ON"
    assert hw["machine_2"]["red_led"]["state"] == False, "Machine 2 Red LED must remain OFF"
    assert hw["buzzer"]["state"] == True, "Buzzer must sound when M1 debounces alarm"
    print("  --> PASS: Machine 1 is RED, Machine 2 remains GREEN, and Buzzer is active!")

    # 5. Test Damaged sound on mic 1 (Machine 2) -> M2 RED, M1 GREEN, Buzzer ON
    print("\n[5] Testing Damaged sound on mic 1 (Machine 2)...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.2)
    post("/api/demo/trigger", {"machine": "pump_id_00", "fault": "cavitation"})
    for i in range(4):
        time.sleep(1.0)
        st = get("/api/status")
        if st["hardware"]["machine_2"]["indicator"] == "RED" and st["hardware"]["buzzer"]["state"]:
            break

    hw = st["hardware"]
    print(f"  Machine 1: {hw['machine_1']['indicator']} (Green={hw['machine_1']['green_led']['state']}, Red={hw['machine_1']['red_led']['state']})")
    print(f"  Machine 2: {hw['machine_2']['indicator']} (Green={hw['machine_2']['green_led']['state']}, Red={hw['machine_2']['red_led']['state']})")
    print(f"  Buzzer: {hw['buzzer']['state']}")

    assert hw["machine_2"]["indicator"] == "RED", "Machine 2 must be RED on mic 1 fault"
    assert hw["machine_2"]["red_led"]["state"] == True, "Machine 2 Red LED must be ON"
    assert hw["machine_2"]["green_led"]["state"] == False, "Machine 2 Green LED must be OFF"
    assert hw["machine_1"]["indicator"] == "GREEN", "Machine 1 MUST REMAIN GREEN when only M2 has fault!"
    assert hw["machine_1"]["green_led"]["state"] == True, "Machine 1 Green LED must remain ON"
    assert hw["machine_1"]["red_led"]["state"] == False, "Machine 1 Red LED must remain OFF"
    assert hw["buzzer"]["state"] == True, "Buzzer must sound when M2 debounces alarm"
    print("  --> PASS: Machine 2 is RED, Machine 1 remains GREEN, and Buzzer is active!")

    # 6. Test Direct WAV Injection: synthetic_broken_wavs on mic 0 -> M1 RED, M2 GREEN, Buzzer ON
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
    print(f"  M1 WAV Test Result: machine={w_res1['machine']}, fault={w_res1['fault']}, health={w_res1['health']}, is_abnormal={w_res1['is_abnormal']}")
    print(f"  Hardware: M1={hw1['machine_1']['indicator']}, M2={hw1['machine_2']['indicator']}, Buzzer={hw1['buzzer']['state']}")
    assert w_res1["is_abnormal"] == True, "Synthetic fault on mic 0 must be abnormal"
    assert hw1["machine_1"]["indicator"] == "RED", "Machine 1 must be RED on mic 0 damaged WAV"
    assert hw1["machine_1"]["red_led"]["state"] == True, "Machine 1 Red LED must be ON"
    assert hw1["machine_2"]["indicator"] == "GREEN", "Machine 2 MUST REMAIN GREEN when mic 0 has damaged WAV"
    assert hw1["machine_2"]["green_led"]["state"] == True, "Machine 2 Green LED must be ON"
    assert hw1["buzzer"]["state"] == True, "Buzzer must be ON on mic 0 debounced fault"
    print("  --> PASS: Synthetic broken WAV on Mic 0 sets M1 to RED, keeps M2 GREEN, and sounds Buzzer!")

    # 7. Test Direct WAV Injection: extreme_damaged_wavs on mic 1 -> M2 RED, M1 GREEN, Buzzer ON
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
    print(f"  M2 WAV Test Result: machine={w_res2['machine']}, fault={w_res2['fault']}, health={w_res2['health']}, is_abnormal={w_res2['is_abnormal']}")
    print(f"  Hardware: M1={hw2['machine_1']['indicator']}, M2={hw2['machine_2']['indicator']}, Buzzer={hw2['buzzer']['state']}")
    assert w_res2["is_abnormal"] == True, "Extreme cavitation on mic 1 must be abnormal"
    assert hw2["machine_2"]["indicator"] == "RED", "Machine 2 must be RED on mic 1 extreme damaged WAV"
    assert hw2["machine_2"]["red_led"]["state"] == True, "Machine 2 Red LED must be ON"
    assert hw2["machine_1"]["indicator"] == "GREEN", "Machine 1 MUST REMAIN GREEN when mic 1 has damaged WAV"
    assert hw2["machine_1"]["green_led"]["state"] == True, "Machine 1 Green LED must be ON"
    assert hw2["buzzer"]["state"] == True, "Buzzer must be ON on mic 1 debounced fault"
    print("  --> PASS: Extreme damaged WAV on Mic 1 sets M2 to RED, keeps M1 GREEN, and sounds Buzzer!")

    # 8. Test Speech Filter Rejection with test.wav on mic 0
    print("\n[8] Testing Speech Filter Voice Rejection on Mic 0...")
    post("/api/demo/trigger", {"reset": True})
    time.sleep(1.0)
    v_res = post("/api/audio/test-file", {"file_path": "data/raw/test.wav", "mic": 0})
    time.sleep(0.3)
    st_v = get("/api/status")
    hw_v = st_v["hardware"]
    print(f"  Voice test result: fault={v_res['fault']}, is_voice={v_res['is_voice']}, health={v_res['health']}")
    print(f"  Hardware after voice: M1={hw_v['machine_1']['indicator']}, M2={hw_v['machine_2']['indicator']}, Buzzer={hw_v['buzzer']['state']}")
    assert v_res["is_voice"] == True, "Speech must be rejected"
    assert hw_v["machine_1"]["indicator"] == "GREEN", "Speech must keep machine 1 indicator GREEN"
    assert hw_v["machine_2"]["indicator"] == "GREEN", "Speech must keep machine 2 indicator GREEN"
    assert hw_v["buzzer"]["state"] == False, "Speech must NOT activate buzzer"
    print("  --> PASS: Speech filter rejection keeps indicators GREEN and buzzer silent!")

    # 9. Test /api/audio/files API discovers synthetic and extreme damaged files
    print("\n[9] Testing /api/audio/files metadata discovery...")
    f_res = get("/api/audio/files")
    f_paths = [f["path"] for f in f_res["files"]]
    print(f"  Discovered {len(f_paths)} audio files.")
    assert any("synthetic_broken_wavs" in p for p in f_paths), "Must include synthetic_broken_wavs"
    assert any("extreme_damaged_wavs" in p for p in f_paths), "Must include extreme_damaged_wavs"
    print("  --> PASS: All synthetic and extreme damaged WAV files cataloged in API.")

    # 10. Test dashboard.monitor import and execution
    print("\n[10] Testing dashboard.monitor direct test execution...")
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from dashboard.monitor import run_monitor
    run_monitor(test_file=Path("synthetic_broken_wavs/synthetic_bearing_fault_mic0.wav"), test_mic=0)
    print("  --> PASS: dashboard.monitor executed cleanly on Windows mock.")

    # Reset back to nominal
    post("/api/demo/trigger", {"reset": True})
    print("\n" + "=" * 65)
    print("ALL 2-MACHINE, 2-MIC HACKATHON DEMO TESTS PASSED (100% SUCCESS)!")
    print("=" * 65)

if __name__ == "__main__":
    run_tests()
