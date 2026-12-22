#!/usr/bin/env python3
"""Kill-test final: kill -9 n8n+Postgres com missao executando;
systemd religa, estado integro, watchdog devolve, reclaim fencing=2,
resultado unico."""
import json, pathlib, subprocess, time, urllib.request
ROOT = pathlib.Path(__file__).parent.parent
WA = json.loads((ROOT / "data/secrets.json").read_text())["webhook_auth"]
MID = f"kill-final-{int(time.time())}"

def wh(op, body):
    req = urllib.request.Request(
        f"http://127.0.0.1:15679/webhook/orq-sql/{op}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", WA["header"]: WA["value"]},
        method="POST")
    for tentativa in range(20):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read() or b"{}")
        except Exception:
            if tentativa == 19: raise
            time.sleep(3)

def main_pid(unit):
    return subprocess.run(["systemctl", "show", "-p", "MainPID", "--value", unit],
                          capture_output=True, text=True).stdout.strip()

print("missao", MID, flush=True)
print("enqueue", wh("enqueue", {"id": MID, "title": "kill-test final", "executor": "qwen"}))
print("claim", wh("claim", {"executor": "qwen", "lease_s": 20}))
for unit in ("orq-n8n.service", "orq-n8n-postgres.service"):
    pid = main_pid(unit)
    print("kill -9", unit, pid, flush=True)
    subprocess.run(["kill", "-9", pid])
t0 = time.time()
while time.time() - t0 < 180:
    try:
        with urllib.request.urlopen("http://127.0.0.1:15679/healthz", timeout=5) as r:
            if r.status == 200:
                break
    except Exception:
        time.sleep(3)
print(f"n8n de volta em {time.time()-t0:.1f}s")
print("estado_pos_kill", wh("estado", {"id": MID}))
time.sleep(22)  # lease de 20s vence
print("watchdog", wh("watchdog", {}))
claim2 = wh("claim", {"executor": "qwen", "lease_s": 300})
print("reclaim", claim2)
assert claim2.get("id") == MID and claim2.get("fencing") == 2, claim2
print("resultado", wh("resultado", {"id": MID, "fencing": 2, "outcome": "ok", "detail": "kill-test final"}))
print("resultado_repetido", wh("resultado", {"id": MID, "fencing": 2, "outcome": "ok", "detail": "kill-test final"}))
print("gate", wh("gate", {"id": MID, "por": "kill-test"}))
print("KILL_TEST_FINAL_OK", MID)
