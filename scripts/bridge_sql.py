#!/usr/bin/env python3
"""Ponte deterministica workflow n8n -> Postgres (fonte da verdade).
Loopback 127.0.0.1:15680, header auth = webhook_auth do spike.
Endpoints POST /enqueue /claim /heartbeat /watchdog /resultado /gate /estado
"""
import json, os, pathlib, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT = pathlib.Path(__file__).parent.parent
WA = json.loads((ROOT / "data/secrets.json").read_text())["webhook_auth"]
ENV = dict(os.environ)
for line in (ROOT / "data/sql.env").read_text().splitlines():
    if "=" in line:
        k, v = line.split("=", 1); ENV[k] = v

def psql(sql):
    r = subprocess.run(["/usr/lib/postgresql/16/bin/psql", "-At", "-v",
                        "ON_ERROR_STOP=1", "-c", sql],
                       env=ENV, capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise RuntimeError(r.stderr[:300])
    return r.stdout.strip()

def q(s):  # literal SQL seguro
    return "'" + str(s).replace("'", "''") + "'"

ROUTES = {
    "/enqueue": lambda b: f"SELECT orq_enfileirar({q(b['id'])},{q(b.get('title',''))},{q(b.get('executor','qwen'))})",
    "/claim": lambda b: f"SELECT orq_claim({q(b.get('executor','qwen'))},{int(b.get('lease_s',600))})",
    "/heartbeat": lambda b: f"SELECT orq_heartbeat({q(b['id'])},{int(b['fencing'])},{int(b.get('lease_s',600))})",
    "/watchdog": lambda b: "SELECT orq_watchdog()",
    "/resultado": lambda b: f"SELECT orq_resultado({q(b['id'])},{int(b['fencing'])},{q(b.get('outcome','ok'))},{q(b.get('detail',''))})",
    "/gate": lambda b: f"SELECT orq_gate({q(b['id'])},{q(b.get('por','bruno'))})",
    "/estado": lambda b: ("SELECT coalesce(jsonb_agg(to_jsonb(m) ORDER BY created_at),'[]'::jsonb) "
                          f"FROM orq_missions m WHERE mission_id={q(b['id'])}"),
}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def reply(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path == "/saude":
            try: psql("SELECT 1"); return self.reply(200, {"ok": True, "sql": True})
            except Exception as e: return self.reply(503, {"ok": False, "erro": str(e)})
        return self.reply(404, {"erro": "rota"})
    def do_POST(self):
        if self.headers.get(WA["header"]) != WA["value"]:
            return self.reply(403, {"erro": "sem_autorizacao"})
        fn = ROUTES.get(self.path)
        if not fn: return self.reply(404, {"erro": "rota"})
        try:
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            out = psql(fn(b))
            return self.reply(200, json.loads(out) if out else {"ok": True})
        except Exception as e:
            return self.reply(500, {"ok": False, "erro": str(e)[:300]})

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 15680), H).serve_forever()
