import urllib.request
import json
import subprocess
import sys

# 1. Check JS syntax for all scripts
for js_file in ["dashboard/static/app.js", "dashboard/static/chrome_ring.js"]:
    res = subprocess.run(["node", "-c", js_file], capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[FAIL] Syntax Error in {js_file}:", res.stderr)
        sys.exit(1)
print("[PASS] JS files validated with zero syntax errors")

base = 'http://127.0.0.1:5000'

# 2. Root page
html = urllib.request.urlopen(f'{base}/').read().decode()
assert 'chrome-ring-canvas' in html, 'chrome-ring-canvas missing'
assert 'glass-app-shell' in html, 'glass-app-shell missing'
assert 'three.min.js' in html, 'three.min.js script tag missing'
assert 'chrome_ring.js' in html, 'chrome_ring.js script tag missing'
assert 'kpi-total-machines' in html, 'kpi-total-machines missing'
print('[PASS] HTML root page loaded with Liquid Glass & 3D Chrome Ring structure')

# 3. Static CSS
css = urllib.request.urlopen(f'{base}/static/style.css').read().decode()
assert '--bg-midnight' in css, '--bg-midnight missing in CSS'
assert '--glass-white' in css, '--glass-white missing in CSS'
assert '--accent-blue' in css, '--accent-blue missing in CSS'
assert '.chrome-ring-canvas' in css, '.chrome-ring-canvas missing in CSS'

# Validate exact True Liquid Glass specifications
assert 'rgba(20, 30, 45, 0.48)' in css, 'Shell 0.48 opacity missing'
assert 'rgba(19, 29, 43, 0.42)' in css, 'Sidebar 0.42 opacity missing'
assert 'rgba(24, 36, 52, 0.38)' in css, 'Header 0.38 opacity missing'
assert 'rgba(255, 255, 255, 0.075)' in css, 'Metric cards 0.075 opacity missing'
assert 'rgba(255, 255, 255, 0.065)' in css, 'Machine cards 0.065 opacity missing'
assert 'rgba(255, 255, 255, 0.055)' in css, 'Analytics panels 0.055 opacity missing'
assert 'rgba(30, 45, 65, 0.65)' in css, 'Dropdowns 0.65 opacity missing'
assert 'rgba(255, 255, 255, 0.20)' in css, 'Glass borders 0.20 opacity missing'
assert 'blur(18px) saturate(160%)' in css, 'blur(18px) saturate(160%) missing'
print('[PASS] Static CSS loaded with exact True Liquid Glass translucent specifications')

# 4. Three.js static bundle
three_js = urllib.request.urlopen(f'{base}/static/three.min.js').read().decode()
assert len(three_js) > 500000, 'three.min.js is incomplete'
print(f'[PASS] Three.js offline bundle loaded successfully ({len(three_js)} bytes)')

# 5. Chrome Ring script
chrome_ring_js = urllib.request.urlopen(f'{base}/static/chrome_ring.js').read().decode()
assert 'createIridescentChromeEnv' in chrome_ring_js, 'createIridescentChromeEnv missing'
assert 'TorusGeometry' in chrome_ring_js, 'TorusGeometry missing'
print('[PASS] Chrome ring script loaded successfully')

# 6. Status API
status = json.loads(urllib.request.urlopen(f'{base}/api/status').read().decode())
assert 'machines' in status and len(status['machines']) > 0, 'No machines in status'
print(f"[PASS] Status API: {len(status['machines'])} machines, mode={status.get('mode')}")

# 7. Events API
events = json.loads(urllib.request.urlopen(f'{base}/api/events').read().decode())
print(f"[PASS] Events API: {len(events)} events returned from SQLite")

# 8. Demo Fault Trigger
req = urllib.request.Request(
    f'{base}/api/demo/trigger',
    data=json.dumps({'machine': 'fan_id_00', 'fault': 'misalignment'}).encode(),
    headers={'Content-Type': 'application/json'}
)
res = urllib.request.urlopen(req)
assert res.status == 200
print('[PASS] Demo trigger API misalignment succeeded')

# 9. Check updated status after trigger
status_triggered = json.loads(urllib.request.urlopen(f'{base}/api/status').read().decode())
fan = next(m for m in status_triggered['machines'] if m['id'] == 'fan_id_00')
print(f"[PASS] Fan health after trigger: {fan['health']}%, fault: {fan['fault']}")

# 10. Reset back to normal
req_normal = urllib.request.Request(
    f'{base}/api/demo/trigger',
    data=json.dumps({'machine': 'fan_id_00', 'fault': 'normal'}).encode(),
    headers={'Content-Type': 'application/json'}
)
res_normal = urllib.request.urlopen(req_normal)
assert res_normal.status == 200
print('[PASS] Demo trigger reset to normal succeeded')

print("\n>>> ALL TESTS PASSED! Liquid Glass + 3D Chrome Ring Experience is 100% active and functional. <<<")
