#!/usr/bin/env python3
"""Prova ponta a ponta: n8n webhook -> ponte -> Postgres -> hub Qwen
(pessoal) -> resultado idempotente -> gate. Missao descartavel nomeada."""
import base64, json, pathlib, subprocess, time, urllib.request
ROOT = pathlib.Path(__file__).parent.parent
WA = json.loads((ROOT / "data/secrets.json").read_text())["webhook_auth"]
MID = f"prova-n8n-sql-{int(time.time())}"
BRANCH = f"missao/orq-n8n-prova-{int(time.time())}"

def wh(op, body):
    req = urllib.request.Request(
        f"http://127.0.0.1:15679/webhook/orq-sql/{op}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", WA["header"]: WA["value"]},
        method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or b"{}")

def ssh_ps(script):
    enc = base64.b64encode(script.encode("utf-16le")).decode()
    cmd = ["ssh", "-F", "~",
           "-o", "HostName=windows-bruno.tail02ad33.ts.net",
           "-o", "HostKeyAlias=windows-bruno",
           "-o", "UserKnownHostsFile=~",
           "-o", "StrictHostKeyChecking=yes",
           "-i", "~", "-o", "IdentitiesOnly=yes",
           "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
           "-o", "ProxyCommand=python3 ~ %h %p",
           "bruno@windows-bruno.tail02ad33.ts.net",
           f"powershell -NoProfile -EncodedCommand {enc}"]
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=120)
    return r.stdout.strip()

print("missao", MID, "branch", BRANCH, flush=True)
print("enqueue", wh("enqueue", {"id": MID, "title": "Prova plataforma n8n+SQL", "executor": "qwen"}), flush=True)
claim = wh("claim", {"executor": "qwen", "lease_s": 900})
print("claim", claim, flush=True)
assert claim.get("ok") and claim.get("id") == MID, claim
fencing = claim["fencing"]

missao = ("Missao descartavel de prova da plataforma Orquestrador n8n+SQL. "
          f"Crie o arquivo prova-n8n-sql.txt com o conteudo exato {MID} OK, "
          "commit e push na branch da missao, e reporte o resultado.")
dispatch = f"""
$ProgressPreference='SilentlyContinue'
try {{
$key = [Environment]::GetEnvironmentVariable('HUB_API_KEY','User')
$body = @{{ repo='qwen-repo-teste'; branch='{BRANCH}'; classe='M0'; missao='{missao}' }} | ConvertTo-Json
$r = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18765/missoes -Headers @{{'X-API-Key'=$key}} -ContentType 'application/json' -Body $body
$r | ConvertTo-Json -Compress
}} catch {{ Write-Output ('DISPATCH_ERRO=' + $_.Exception.Message) }}
"""
out = ssh_ps(dispatch)
print("hub_dispatch", out, flush=True)
hub_id = json.loads(out.splitlines()[-1])["id"]

status = ""
deadline = time.time() + 480
while time.time() < deadline:
    time.sleep(25)
    print("heartbeat", wh("heartbeat", {"id": MID, "fencing": fencing, "lease_s": 900}), flush=True)
    poll = f"""
$ProgressPreference='SilentlyContinue'
$key = [Environment]::GetEnvironmentVariable('HUB_API_KEY','User')
$r = Invoke-RestMethod -Uri http://127.0.0.1:18765/missoes/{hub_id} -Headers @{{'X-API-Key'=$key}}
@{{status=$r.status; saida=([string]$r.saida).Substring(0,[Math]::Min(300,([string]$r.saida).Length))}} | ConvertTo-Json -Compress
"""
    out = ssh_ps(poll)
    print("hub_status", out, flush=True)
    status = json.loads(out.splitlines()[-1])["status"]
    if status in ("concluida", "falhou"):
        break

outcome = "ok" if status == "concluida" else "falhou"
detail = f"hub_qwen={hub_id} status={status} branch={BRANCH}"
print("resultado", wh("resultado", {"id": MID, "fencing": fencing, "outcome": outcome, "detail": detail}), flush=True)
print("resultado_repetido", wh("resultado", {"id": MID, "fencing": fencing, "outcome": outcome, "detail": detail}), flush=True)
if outcome == "ok":
    print("gate", wh("gate", {"id": MID, "por": "prova-automatizada"}), flush=True)
print("estado", wh("estado", {"id": MID}), flush=True)
print("PROVA_FIM", MID, status)
