#!/usr/bin/env python3
"""Nucleo deterministico do spike Orquestrador-n8n.

Mesmas transicoes dos workflows (nos Code), testavel sem n8n.
Estado em SQLite local (fallback/oraculo); no n8n, data tables.
Compensacoes: idempotencia por ID, fencing token monotono,
intent-before-effect (evento gravado antes da transicao).
"""
import json
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS missions(
  id TEXT PRIMARY KEY, title TEXT, state TEXT, executor TEXT,
  fencing INTEGER DEFAULT 0, lease_until REAL DEFAULT 0,
  result TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, mission_id TEXT,
  kind TEXT, detail TEXT, at REAL);
CREATE TABLE IF NOT EXISTS claims(
  mission_id TEXT, fencing INTEGER, executor TEXT,
  claimed_at REAL, lease_until REAL, PRIMARY KEY(mission_id, fencing));
"""


class Core:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def _event(self, mid, kind, detail=""):
        self.db.execute(
            "INSERT INTO events(mission_id,kind,detail,at) VALUES(?,?,?,?)",
            (mid, kind, detail, time.time()))

    def _get(self, mid):
        return self.db.execute(
            "SELECT * FROM missions WHERE id=?", (mid,)).fetchone()

    def enqueue(self, mid, title, executor="qwen"):
        """Idempotente: mesmo ID de novo = no-op nomeado."""
        if self._get(mid):
            return {"ok": True, "noop": "ja_existe", "id": mid}
        now = time.time()
        self._event(mid, "intent_enqueue", title)
        self.db.execute(
            "INSERT INTO missions(id,title,state,executor,created_at,updated_at)"
            " VALUES(?,?, 'aguardando',?,?,?)", (mid, title, executor, now, now))
        self._event(mid, "enfileirada")
        self.db.commit()
        return {"ok": True, "id": mid, "state": "aguardando"}

    def claim(self, executor, lease_s=180):
        """Claim serial: so claim se nada executando com lease vivo."""
        now = time.time()
        busy = self.db.execute(
            "SELECT id FROM missions WHERE state='executando' AND lease_until>?",
            (now,)).fetchone()
        if busy:
            return {"ok": False, "motivo": "serial_ocupado", "executando": busy["id"]}
        row = self.db.execute(
            "SELECT * FROM missions WHERE state='aguardando'"
            " ORDER BY created_at LIMIT 1").fetchone()
        if not row:
            return {"ok": False, "motivo": "fila_vazia"}
        fencing = row["fencing"] + 1
        lease = now + lease_s
        self._event(row["id"], "intent_claim", f"fencing={fencing}")
        self.db.execute(
            "UPDATE missions SET state='executando',executor=?,fencing=?,"
            "lease_until=?,updated_at=? WHERE id=? AND state='aguardando'",
            (executor, fencing, lease, now, row["id"]))
        self.db.execute(
            "INSERT INTO claims VALUES(?,?,?,?,?)",
            (row["id"], fencing, executor, now, lease))
        self._event(row["id"], "claim", f"fencing={fencing} executor={executor}")
        self.db.commit()
        return {"ok": True, "id": row["id"], "fencing": fencing,
                "lease_until": lease}

    def heartbeat(self, mid, fencing, lease_s=180):
        row = self._get(mid)
        if not row or row["state"] != "executando":
            return {"ok": False, "motivo": "nao_executando"}
        if fencing != row["fencing"]:
            return {"ok": False, "motivo": "fencing_velho"}
        lease = time.time() + lease_s
        self.db.execute(
            "UPDATE missions SET lease_until=?,updated_at=? WHERE id=?",
            (lease, time.time(), mid))
        self._event(mid, "heartbeat", f"fencing={fencing}")
        self.db.commit()
        return {"ok": True, "lease_until": lease}

    def watchdog(self):
        """Lease vencido: devolve a fila (fencing sobe no proximo claim)."""
        now = time.time()
        rows = self.db.execute(
            "SELECT id FROM missions WHERE state='executando' AND lease_until<=?",
            (now,)).fetchall()
        out = []
        for r in rows:
            self._event(r["id"], "intent_watchdog", "lease_vencido")
            self.db.execute(
                "UPDATE missions SET state='aguardando',updated_at=? WHERE id=?",
                (now, r["id"]))
            self._event(r["id"], "watchdog_devolvida")
            out.append(r["id"])
        self.db.commit()
        return {"ok": True, "devolvidas": out}

    def result(self, mid, fencing, outcome, detail=""):
        """Idempotente por ID; fencing velho rejeitado; divergente = erro."""
        row = self._get(mid)
        if not row:
            return {"ok": False, "motivo": "missao_desconhecida"}
        payload = json.dumps({"outcome": outcome, "detail": detail},
                             sort_keys=True)
        if row["state"] in ("em_revisao", "gate_bruno", "concluida", "bloqueada"):
            if row["result"] == payload:
                return {"ok": True, "noop": "resultado_repetido", "id": mid}
            self._event(mid, "erro_resultado_divergente", payload)
            self.db.commit()
            return {"ok": False, "motivo": "resultado_divergente"}
        if row["state"] != "executando":
            return {"ok": False, "motivo": f"estado_{row['state']}"}
        if fencing != row["fencing"]:
            self._event(mid, "erro_fencing_velho",
                        f"recebido={fencing} atual={row['fencing']}")
            self.db.commit()
            return {"ok": False, "motivo": "fencing_velho"}
        new_state = "em_revisao" if outcome == "ok" else "bloqueada"
        self._event(mid, "intent_resultado", payload)
        self.db.execute(
            "UPDATE missions SET state=?,result=?,updated_at=? WHERE id=?",
            (new_state, payload, time.time(), mid))
        self._event(mid, "resultado", new_state)
        self.db.commit()
        return {"ok": True, "id": mid, "state": new_state}

    def gate(self, mid, aprovado, por="bruno"):
        row = self._get(mid)
        if not row or row["state"] not in ("em_revisao", "gate_bruno"):
            return {"ok": False, "motivo": "fora_de_gate"}
        new_state = "concluida" if aprovado else "bloqueada"
        self._event(mid, "intent_gate", f"aprovado={aprovado} por={por}")
        self.db.execute(
            "UPDATE missions SET state=?,updated_at=? WHERE id=?",
            (new_state, time.time(), mid))
        self._event(mid, "gate", new_state)
        self.db.commit()
        return {"ok": True, "id": mid, "state": new_state}

    def snapshot(self):
        missions = [dict(r) for r in self.db.execute(
            "SELECT id,title,state,executor,fencing FROM missions"
            " ORDER BY created_at")]
        events = self.db.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]
        return {"missions": missions, "events": events}
