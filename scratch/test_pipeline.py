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
    print("=" * 60)
    print("MACHINE WHISPERER HARDWARE & DIAGNOSTICS TEST SUITE")
    print("=" * 60)

    # 1. Status & Hardware Configuration
    print("\n[1] Testing GET /api/status & Hardware Pinout...")
    status = get("/api/status")
    print(f" Mode: {status['mode']}")
    print(f" Sample Rate: {status['sample_rate']} Hz, Channels: {status['channels']}")
    hw = status.get("hardware", {})
    print(f" Platform: {hw.get('platform')}")
    print(f" Green LED: {hw.get('green_led')}")
    print(f" Red LED: {hw.get('red_led')}")
    print(f" Buzzer: {hw.get('buzzer')}")
    i2s = hw.get("i2s_microphones", {})
    print(f" I2S Microphones: {i2s}")

    assert hw['green_led']['bcm'] == 5, "Green LED BCM must be 5"
    assert hw['green_led']['physical_pin'] == 29, "Green LED physical pin must be 29"
    assert hw['red_led']['bcm'] == 6, "Red LED BCM must be 6"
    assert hw['red_led']['physical_pin'] == 31, "Red LED physical pin must be 31"
    assert hw['buzzer']['bcm'] == 22, "Buzzer BCM must be 22"
    assert hw['buzzer']['physical_pin'] == 15, "Buzzer physical pin must be 15"
    assert hw['buzzer']['active_low'] == True, "Buzzer must be active_low"
    assert "INMP441" in i2s['model'], "Microphone model must include INMP441"
    assert i2s['bclk_pin']['bcm'] == 18, "BCLK must be BCM 18"
    assert i2s['lrclk_pin']['bcm'] == 19, "LRCLK must be BCM 19"
    assert i2s['dout_pin']['bcm'] == 20, "DOUT must be BCM 20"
    print("  --> PASS: Hardware Pinout configuration matches Raspberry Pi 4 specs exactly.")

    # 2. List Audio Files
    print("\n[2] Testing GET /api/audio/files...")
    files_res = get("/api/audio/files")
    files = files_res.get("files", [])
    print(f" Found {len(files)} audio files:")
    for f in files:
        print(f"   - {f.get('name', f.get('filename'))} ({f.get('size_kb', 0)} KB)")
    assert any("test.wav" in f.get('name', '') or "test.wav" in f.get('filename', '') for f in files), "test.wav must be available"
    print("  --> PASS: Audio files discovered.")

    # 3. Audio File Test - Speech Filter Rejection
    print("\n[3] Testing Speech Filter with data/raw/test.wav...")
    voice_res = post("/api/audio/test-file", {"file_path": "data/raw/test.wav"})
    print(f" Diagnosis: machine={voice_res['machine']}, health={voice_res['health']}%, fault={voice_res['fault']}, score={voice_res['score']}, is_voice={voice_res['is_voice']}, is_abnormal={voice_res['is_abnormal']}")
    assert voice_res['is_voice'] == True, "test.wav should be detected as voice"
    assert voice_res['health'] == 100, "Health should remain 100 for speech ignored"
    assert voice_res['is_abnormal'] == False, "Speech ignored should NOT trigger abnormal state"
    assert voice_res['fault'].lower() == "voice_ignored", "Fault should be voice_ignored"

    # Verify hardware actuators after voice test
    time.sleep(0.2)
    st = get("/api/status")
    hw_st = st['hardware']
    print(f" Actuator states after voice: Green={hw_st['green_led']['state']}, Red={hw_st['red_led']['state']}, Buzzer={hw_st['buzzer']['state']}")
    assert hw_st['green_led']['state'] == True, "Green LED should be ON"
    assert hw_st['red_led']['state'] == False, "Red LED should be OFF"
    assert hw_st['buzzer']['state'] == False, "Buzzer should be OFF"
    print("  --> PASS: Speech correctly rejected! Actuators remain safe (Green ON, Red/Buzzer OFF).")

    # 4. Audio File Test - Anomaly Audio
    print("\n[4] Testing Anomaly Detection with bearing_wear_sample.wav...")
    anomaly_res = post("/api/audio/test-file", {"file_path": "data/raw/bearing_wear_sample.wav"})
    print(f" Diagnosis: machine={anomaly_res['machine']}, health={anomaly_res['health']}%, fault={anomaly_res['fault']}, score={anomaly_res['score']:.4f}, is_abnormal={anomaly_res['is_abnormal']}")
    assert anomaly_res['is_voice'] == False, "Bearing sample should not be voice"
    assert anomaly_res['is_abnormal'] == True, "Bearing sample should trigger anomaly"

    time.sleep(0.2)
    st = get("/api/status")
    hw_st = st['hardware']
    print(f" Actuator states after anomaly: Green={hw_st['green_led']['state']}, Red={hw_st['red_led']['state']}, Buzzer={hw_st['buzzer']['state']}")
    assert hw_st['red_led']['state'] == True, "Red LED should be ON for anomaly"
    assert hw_st['buzzer']['state'] == True, "Buzzer should be ACTIVE for anomaly"
    assert hw_st['green_led']['state'] == False, "Green LED should be OFF for anomaly"
    print("  --> PASS: Anomaly detected! Red LED and Buzzer activated.")

    # 5. Fault Simulation & Debouncer Logic
    print("\n[5] Testing Fault Injection and Debouncer via /api/demo/trigger...")
    # Trigger voice_ignored
    trig_voice = post("/api/demo/trigger", {"machine": "fan_id_00", "fault": "voice_ignored"})
    assert trig_voice['status'] == 'ok'
    time.sleep(1.1)
    st = get("/api/status")
    fan = next(m for m in st['machines'] if m['id'] == 'fan_id_00')
    print(f" Fan after voice trigger: fault={fan['fault']}, is_voice={fan['is_voice']}, alarm={fan['alarm']}, health={fan['health']}")
    assert fan['is_voice'] == True, "is_voice must be True"
    assert fan['alarm'] == False, "alarm must be False"
    assert st['hardware']['green_led']['state'] == True, "Green LED should be ON"
    assert st['hardware']['buzzer']['state'] == False, "Buzzer should be OFF"
    print("  --> PASS: Simulation voice_ignored suppresses alarm and keeps buzzer silent.")

    # Trigger bearing_wear
    print(" Injecting bearing_wear fault...")
    post("/api/demo/trigger", {"machine": "fan_id_00", "fault": "bearing_wear"})
    # Wait for debouncer (needs 3 consecutive ticks)
    for i in range(4):
        time.sleep(1.0)
        st = get("/api/status")
        fan = next(m for m in st['machines'] if m['id'] == 'fan_id_00')
        print(f"   Tick {i+1}: health={fan['health']}%, fault={fan['fault']}, alarm={fan['alarm']}, debouncer={fan['debouncer_history']}")
        if fan['alarm']:
            break

    assert fan['alarm'] == True, "Alarm should trip after debouncer window"
    assert st['hardware']['red_led']['state'] == True, "Red LED should be ON during alarm"
    assert st['hardware']['buzzer']['state'] == True, "Buzzer should be ACTIVE during alarm"
    print("  --> PASS: Debouncer tripped alarm and activated Red LED + Buzzer.")

    # Reset back to normal
    print(" Resetting machine back to normal...")
    post("/api/demo/trigger", {"machine": "fan_id_00", "fault": "normal"})
    # Wait for debouncer to clear
    for i in range(4):
        time.sleep(1.0)
        st = get("/api/status")
        fan = next(m for m in st['machines'] if m['id'] == 'fan_id_00')
        if not fan['alarm']:
            break
    print(f"   Cleared: health={fan['health']}%, alarm={fan['alarm']}")
    assert fan['alarm'] == False, "Alarm should clear"
    assert st['hardware']['green_led']['state'] == True, "Green LED should be restored"
    assert st['hardware']['red_led']['state'] == False, "Red LED should turn OFF"
    assert st['hardware']['buzzer']['state'] == False, "Buzzer should turn OFF"
    print("  --> PASS: Normal state restored successfully.")

    # 6. Threshold Calibration API
    print("\n[6] Testing /api/calibrate endpoint...")
    cal_res = post("/api/calibrate", {"machine": "fan_id_00", "threshold": -0.155})
    print(f" Calibrated threshold result: {cal_res}")
    assert cal_res['status'] == 'ok'
    assert abs(cal_res['threshold'] - (-0.155)) < 1e-4

    # Verify updated threshold in /api/status
    st = get("/api/status")
    fan = next(m for m in st['machines'] if m['id'] == 'fan_id_00')
    print(f" Current fan threshold in status: {fan['threshold']}")
    assert abs(fan['threshold'] - (-0.155)) < 1e-4
    print("  --> PASS: Threshold updated and reflected in live telemetry.")

    # 7. SQLite Events Log
    print("\n[7] Testing GET /api/events for persistent SQLite logging...")
    events = get("/api/events")
    print(f" Total logged events in SQLite: {len(events)}")
    fault_types = {e['fault'] for e in events}
    print(f" Recorded fault types: {fault_types}")
    assert any("VOICE" in f or "voice" in f for f in fault_types), "Events log should contain speech filtered entries"
    assert any("BEARING" in f or "bearing" in f for f in fault_types), "Events log should contain bearing wear entries"
    print("  --> PASS: SQLite event logging verified with both speech and fault events.")

    print("\n" + "=" * 60)
    print("ALL TESTS PASSED SUCCESSFULLY (100% COMPLIANT)!")
    print("=" * 60)

if __name__ == "__main__":
    run_tests()
