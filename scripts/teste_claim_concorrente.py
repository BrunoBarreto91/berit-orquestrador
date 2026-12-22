#!/usr/bin/env python3
"""Claim concorrente real: N claims simultaneos, 1 missao aguardando.

Fecha o ponto aberto do RELATORIO.md (corrida get->update nas data
tables). Esperado por rodada: exatamente 1 linha em orq_claims, 1
evento 'claim' e missao 'executando' com fencing=1. Mais que isso =
corrida provada. Nao toca a fila real: so webhooks do spike em
loopback e missoes sinteticas, fechadas via resultado+gate ao fim.
"""
import concurrent.futures
import json
import pathlib
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).parent.parent
BASE = "http://127.0.0.1:15679"
KEY = json.loads((ROOT / "data/secrets.json").read_text())["api_key"]
_WA = json.loads((ROOT / "data/secrets.json").read_text())["webhook_auth"]
PARALELOS = 10
RODADAS = 3


def post(path, body):
    req = urllib.request.Request(
        BASE + "/webhook/orq/" + path,
        data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header(_WA["header"], _WA["value"])
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        return e.code, json.loads(raw) if raw else {}


def rows(table):
    req = urllib.request.Request(BASE + "/api/v1/data-tables?limit=100")
    req.add_header("X-N8N-API-KEY", KEY)
    with urllib.request.urlopen(req, timeout=30) as r:
        tables = {t["name"]: t["id"] for t in json.loads(r.read())["data"]}
    req = urllib.request.Request(
        f"{BASE}/api/v1/data-tables/{tables[table]}/rows?limit=100")
    req.add_header("X-N8N-API-KEY", KEY)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read()).get("data") or []


def rodada(n):
    mid = f"spike-conc-{int(time.time())}-{n}"
    post("enfileirar", {"id": mid, "title": "claim concorrente",
                        "executor": "qwen"})
    barreira = threading.Barrier(PARALELOS)

    def claim(i):
        barreira.wait(timeout=30)
        try:
            return post("claim", {"executor": f"exec-{i}",
                                  "lease_s": 180})
        except Exception as e:  # noqa: BLE001 - registrar, nao esconder
            return None, {"erro": type(e).__name__}

    with concurrent.futures.ThreadPoolExecutor(PARALELOS) as pool:
        respostas = list(pool.map(claim, range(PARALELOS)))

    missao = next(m for m in rows("orq_missions")
                  if m["mission_id"] == mid)
    claims = [c for c in rows("orq_claims") if c["mission_id"] == mid]
    eventos = [e for e in rows("orq_events")
               if e["mission_id"] == mid and e["kind"] == "claim"]
    ocupados = sum(1 for _, r in respostas
                   if isinstance(r, dict)
                   and r.get("motivo") == "serial_ocupado")
    perdidos = sum(1 for st, r in respostas
                   if st == 409 and isinstance(r, dict)
                   and r.get("motivo") in ("claim_perdido",
                                           "serial_ocupado"))
    vencedores = sum(1 for st, _ in respostas if st == 200)
    vazias = sum(1 for _, r in respostas if r == {})
    print(f"rodada {n}: missao={mid} estado={missao['state']} "
          f"fencing={missao['fencing']} executor={missao['executor']} "
          f"claims_gravados={len(claims)} eventos_claim={len(eventos)} "
          f"serial_ocupado={ocupados}/{PARALELOS} "
          f"perdedores_409_nomeados={perdidos}/{PARALELOS} "
          f"vencedores_200={vencedores} "
          f"respostas_vazias={vazias}/{PARALELOS}")
    print("  claims:", [(c["executor"], c["fencing"]) for c in claims])
    ok = (missao["state"] == "executando" and missao["fencing"] == 1
          and len(claims) == 1 and len(eventos) == 1
          and vencedores == 1 and perdidos == PARALELOS - 1
          and vazias == 0)
    # Fecha a missao sintetica para nao deixar estado pendurado.
    post("resultado", {"id": mid, "fencing": missao["fencing"],
                       "outcome": "ok", "detail": "claim concorrente"})
    post("gate", {"id": mid, "aprovado": True, "por": "spike-conc"})
    return ok


if __name__ == "__main__":
    resultados = [rodada(n) for n in range(1, RODADAS + 1)]
    if all(resultados):
        print(f"CLAIM CONCORRENTE OK: {RODADAS} rodadas x "
              f"{PARALELOS} claims simultaneos, 1 vencedor por rodada")
    else:
        raise SystemExit("CORRIDA PROVADA: claim duplicado em alguma "
                         "rodada (ver claims_gravados acima)")
