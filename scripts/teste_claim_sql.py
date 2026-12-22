#!/usr/bin/env python3
"""Claim concorrente no Postgres: 3 rodadas x 10, 1 vencedor nomeado."""
import concurrent.futures, json, os, pathlib, subprocess, threading, time
ROOT = pathlib.Path(__file__).parent.parent
env = dict(os.environ)
for line in (ROOT / "data/sql.env").read_text().splitlines():
    k, v = line.split("=", 1); env[k] = v

def psql(sql, db=None):
    e = dict(env)
    if db: e["PGDATABASE"] = db
    r = subprocess.run(["/usr/lib/postgresql/16/bin/psql", "-At", "-v",
                        "ON_ERROR_STOP=1", "-c", sql],
                       env=e, capture_output=True, text=True, timeout=30)
    if r.returncode: raise SystemExit(f"psql falhou: {r.stderr[:300]}")
    return r.stdout.strip()

psql("SELECT 1", db="postgres")
exists = psql("SELECT 1 FROM pg_database WHERE datname='orq_spike'",
              db="postgres")
if not exists: psql("CREATE DATABASE orq_spike", db="postgres")
subprocess.run(["/usr/lib/postgresql/16/bin/psql", "-v", "ON_ERROR_STOP=1",
                "-q", "-f", str(ROOT / "sql/schema.sql")],
               env=env, check=True, capture_output=True, text=True)
print("schema aplicado em orq_spike")

for rodada in range(1, 4):
    mid = f"sql-conc-{int(time.time())}-{rodada}"
    print(psql(f"SELECT orq_enfileirar('{mid}','claim sql','qwen')"))
    barreira = threading.Barrier(10)
    def claim(i):
        barreira.wait(timeout=30)
        return json.loads(psql(
            f"SELECT orq_claim('exec-{i}', 180)"))
    with concurrent.futures.ThreadPoolExecutor(10) as pool:
        resp = list(pool.map(claim, range(10)))
    vencedores = [r for r in resp if r.get("ok")]
    motivos = sorted(r.get("motivo", "?") for r in resp if not r.get("ok"))
    claims = psql(f"SELECT count(*) FROM orq_claims "
                  f"WHERE mission_id='{mid}'")
    eventos = psql(f"SELECT count(*) FROM orq_events "
                   f"WHERE mission_id='{mid}' AND kind='claim'")
    print(f"rodada {rodada}: vencedores={len(vencedores)} "
          f"fencing={vencedores[0]['fencing'] if vencedores else '-'} "
          f"perdedores={motivos} claims={claims} eventos={eventos}")
    assert len(vencedores) == 1 and claims == "1" and eventos == "1"
    assert all(m in ("serial_ocupado", "claim_perdido", "fila_vazia")
               for m in motivos), motivos
    f = vencedores[0]["fencing"]
    print(psql(f"SELECT orq_resultado('{mid}',{f},'ok','sql conc')"))
    print(psql(f"SELECT orq_resultado('{mid}',{f},'ok','sql conc')"))
print("CLAIM SQL OK: 3 rodadas x 10, 1 vencedor, perdedores nomeados")
