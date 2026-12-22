#!/usr/bin/env python3
"""Gera os workflows JSON versionados do spike (fonte: este script)."""
import json
import pathlib
import uuid

OUT = pathlib.Path(__file__).parent.parent / "workflows"
OUT.mkdir(exist_ok=True)


def nid():
    return str(uuid.uuid4())


def node(name, typ, version, params, x, y):
    return {"parameters": params, "id": nid(), "name": name,
            "type": typ, "typeVersion": version, "position": [x, y]}


_CRED_FILE = pathlib.Path(__file__).parent.parent / "data" / \
    "webhook-credential.json"
_CRED = json.loads(_CRED_FILE.read_text()) if _CRED_FILE.exists() else \
    {"id": "PREENCHER-CREDENCIAL", "name": "orq-webhook-auth"}


def webhook(path):
    # Header auth obrigatorio (I4): segredo vive na credencial do n8n,
    # workflow versionado carrega so a referencia id/nome.
    n = node("Webhook", "n8n-nodes-base.webhook", 2,
             {"httpMethod": "POST", "path": path,
              "authentication": "headerAuth",
              "responseMode": "responseNode", "options": {}}, 0, 0)
    n["credentials"] = {"httpHeaderAuth": _CRED}
    return n


def dt(name, operation, table, x, y, conditions=None, columns=None,
       return_all=False):
    p = {"resource": "row", "operation": operation,
         "dataTableId": {"__rl": True, "value": table, "mode": "name"}}
    if conditions is not None:
        p["matchType"] = "allConditions"
        p["filters"] = {"conditions": conditions}
    if columns is not None:
        p["columns"] = {"mappingMode": "defineBelow", "value": columns,
                        "schema": [], "attemptToConvertTypes": False,
                        "convertFieldsToString": False}
    if return_all:
        p["returnAll"] = True
    p["options"] = {}
    n = node(name, "n8n-nodes-base.dataTable", 1.1, p, x, y)
    if operation in ("get", "update"):
        # update sem linha casada precisa fluir para o no de conferencia
        # responder motivo nomeado, nunca {} silencioso.
        n["alwaysOutputData"] = True
    return n


def cond(key, op, value=None):
    c = {"keyName": key, "condition": op}
    if value is not None:
        c["keyValue"] = value
    return c


def code(name, js, x, y):
    return node(name, "n8n-nodes-base.code", 2,
                {"mode": "runOnceForAllItems", "jsCode": js}, x, y)


def if_ok(name, x, y, expr="={{ $json.ok }}"):
    return node(name, "n8n-nodes-base.if", 2.2,
                {"conditions": {"options": {"caseSensitive": True,
                                            "leftValue": "",
                                            "typeValidation": "loose"},
                                "conditions": [{
                                    "id": nid(), "leftValue": expr,
                                    "rightValue": True,
                                    "operator": {"type": "boolean",
                                                 "operation": "true",
                                                 "singleValue": True}}],
                                "combinator": "and"}, "options": {}}, x, y)


def respond(name, x, y, code_http=200):
    return node(name, "n8n-nodes-base.respondToWebhook", 1.1,
                {"respondWith": "json",
                 "responseBody": "={{ JSON.stringify($json) }}",
                 "options": {"responseCode": code_http}}, x, y)


def wire(nodes, edges):
    """edges: list of (src, dst, src_output_index)"""
    conns = {}
    for src, dst, idx in edges:
        conns.setdefault(src, {"main": []})
        while len(conns[src]["main"]) <= idx:
            conns[src]["main"].append([])
        conns[src]["main"][idx].append(
            {"node": dst, "type": "main", "index": 0})
    return conns


def save(name, nodes, edges, settings=None):
    wf = {"name": name, "nodes": nodes,
          "connections": wire(nodes, edges),
          "settings": settings or {"executionOrder": "v1"},
          "pinData": {}}
    path = OUT / (name + ".json")
    path.write_text(json.dumps(wf, indent=2, ensure_ascii=False))
    print(path.name, len(nodes), "nos")


BODY = "$('Webhook').first().json.body"

# 1) enfileirar (idempotente por mission_id)
save("orq-enfileirar", [
    webhook("orq/enfileirar"),
    dt("Buscar missao", "get", "orq_missions", 220, 0,
       conditions=[cond("mission_id", "eq", f"={{{{ {BODY}.id }}}}")]),
    code("Decidir", f"""
const body = {BODY};
if (!body.id) throw new Error('mission_id obrigatorio');
const existe = $input.all().some(i => i.json.mission_id === body.id);
const now = Date.now();
return [{{json: existe
  ? {{ok:true, noop:'ja_existe', id:body.id, gravar:false}}
  : {{ok:true, id:body.id, state:'aguardando', gravar:true,
      mission_id:body.id, title:body.title||'', executor:body.executor||'qwen',
      fencing:0, lease_until:0, result:'', created_ms:now}}}}];
""", 440, 0),
    if_ok("Gravar?", 660, 0, "={{ $json.gravar }}"),
    dt("Inserir missao", "insert", "orq_missions", 880, -80, columns={
        "mission_id": "={{ $json.mission_id }}", "title": "={{ $json.title }}",
        "state": "aguardando", "executor": "={{ $json.executor }}",
        "fencing": 0, "lease_until": 0, "result": "",
        "created_ms": "={{ $json.created_ms }}"}),
    dt("Evento", "insert", "orq_events", 1100, -80, columns={
        "mission_id": f"={{{{ {BODY}.id }}}}",
        "kind": "enfileirada", "detail": "", "at_ms": "={{ Date.now() }}"}),
    respond("Responder gravado", 1320, -80),
    respond("Responder noop", 880, 120),
], [("Webhook", "Buscar missao", 0), ("Buscar missao", "Decidir", 0),
    ("Decidir", "Gravar?", 0), ("Gravar?", "Inserir missao", 0),
    ("Gravar?", "Responder noop", 1), ("Inserir missao", "Evento", 0),
    ("Evento", "Responder gravado", 0)])

# 2) claim serial + fencing
save("orq-claim", [
    webhook("orq/claim"),
    dt("Todas missoes", "get", "orq_missions", 220, 0,
       conditions=[cond("mission_id", "isNotEmpty")], return_all=True),
    code("Decidir claim", f"""
const body = {BODY};
const now = Date.now();
const rows = $input.all().map(i => i.json).filter(r => r.mission_id);
const busy = rows.find(r => r.state === 'executando' && Number(r.lease_until) > now);
if (busy) return [{{json: {{ok:false, motivo:'serial_ocupado', executando:busy.mission_id}}}}];
const fila = rows.filter(r => r.state === 'aguardando')
                 .sort((a,b) => Number(a.created_ms) - Number(b.created_ms));
if (!fila.length) return [{{json: {{ok:false, motivo:'fila_vazia'}}}}];
const m = fila[0];
const fencing = Number(m.fencing || 0) + 1;
const lease = now + (body.lease_s || 180) * 1000;
return [{{json: {{ok:true, id:m.mission_id, mission_id:m.mission_id,
  fencing, lease_until:lease, executor:body.executor || 'qwen'}}}}];
""", 440, 0),
    if_ok("Claim ok?", 660, 0),
    dt("Marcar executando", "update", "orq_missions", 880, -80,
       conditions=[cond("mission_id", "eq", "={{ $json.mission_id }}"),
                   cond("state", "eq", "aguardando")],
       columns={"state": "executando", "fencing": "={{ $json.fencing }}",
                "lease_until": "={{ $json.lease_until }}",
                "executor": "={{ $json.executor }}"}),
    code("Conferir update", """
const decisao = $('Decidir claim').first().json;
const ganhou = $input.all().some(i =>
  i.json.mission_id === decisao.mission_id
  && i.json.state === 'executando'
  && Number(i.json.fencing) === Number(decisao.fencing));
return [{json: ganhou
  ? {ok:true, id:decisao.mission_id, mission_id:decisao.mission_id,
     fencing:decisao.fencing, lease_until:decisao.lease_until,
     executor:decisao.executor}
  : {ok:false, motivo:'claim_perdido', id:decisao.mission_id}}];
""", 990, -80),
    if_ok("Ganhou claim?", 1100, -80),
    dt("Registrar claim", "insert", "orq_claims", 1320, -160, columns={
        "mission_id": "={{ $json.mission_id }}",
        "fencing": "={{ $json.fencing }}",
        "executor": "={{ $json.executor }}",
        "claimed_ms": "={{ Date.now() }}",
        "lease_until": "={{ $json.lease_until }}"}),
    dt("Evento claim", "insert", "orq_events", 1540, -160, columns={
        "mission_id": "={{ $json.mission_id }}", "kind": "claim",
        "detail": "={{ 'fencing=' + $json.fencing }}",
        "at_ms": "={{ Date.now() }}"}),
    respond("Responder claim", 1760, -160),
    respond("Responder claim perdido", 1320, 40, code_http=409),
    respond("Responder sem claim", 880, 120, code_http=409),
], [("Webhook", "Todas missoes", 0), ("Todas missoes", "Decidir claim", 0),
    ("Decidir claim", "Claim ok?", 0),
    ("Claim ok?", "Marcar executando", 0),
    ("Claim ok?", "Responder sem claim", 1),
    ("Marcar executando", "Conferir update", 0),
    ("Conferir update", "Ganhou claim?", 0),
    ("Ganhou claim?", "Registrar claim", 0),
    ("Ganhou claim?", "Responder claim perdido", 1),
    ("Registrar claim", "Evento claim", 0),
    ("Evento claim", "Responder claim", 0)])

# 3) resultado idempotente + fencing
save("orq-resultado", [
    webhook("orq/resultado"),
    dt("Buscar missao", "get", "orq_missions", 220, 0,
       conditions=[cond("mission_id", "eq", f"={{{{ {BODY}.id }}}}")]),
    code("Validar resultado", f"""
const body = {BODY};
const row = $input.all().map(i => i.json).find(r => r.mission_id === body.id);
if (!row) return [{{json: {{ok:false, motivo:'missao_desconhecida', gravar:false}}}}];
const payload = JSON.stringify({{outcome:body.outcome, detail:body.detail||''}});
const fechados = ['em_revisao','gate_bruno','concluida','bloqueada'];
if (fechados.includes(row.state)) {{
  if (row.result === payload)
    return [{{json: {{ok:true, noop:'resultado_repetido', id:body.id, gravar:false}}}}];
  return [{{json: {{ok:false, motivo:'resultado_divergente', id:body.id,
    gravar:true, kind:'erro_resultado_divergente', mission_id:body.id}}}}];
}}
if (row.state !== 'executando')
  return [{{json: {{ok:false, motivo:'estado_'+row.state, gravar:false}}}}];
if (Number(body.fencing) !== Number(row.fencing))
  return [{{json: {{ok:false, motivo:'fencing_velho', id:body.id,
    gravar:true, kind:'erro_fencing_velho', mission_id:body.id}}}}];
const state = body.outcome === 'ok' ? 'em_revisao' : 'bloqueada';
return [{{json: {{ok:true, id:body.id, mission_id:body.id, state,
  result:payload, gravar:true, kind:'resultado'}}}}];
""", 440, 0),
    if_ok("Gravar?", 660, 0, "={{ $json.gravar }}"),
    if_ok("Sucesso?", 880, -80),
    dt("Fechar missao", "update", "orq_missions", 1100, -160,
       conditions=[cond("mission_id", "eq", "={{ $json.mission_id }}"),
                   cond("state", "eq", "executando")],
       columns={"state": "={{ $json.state }}",
                "result": "={{ $json.result }}"}),
    dt("Evento resultado", "insert", "orq_events", 1320, -160, columns={
        "mission_id": "={{ $json.mission_id }}", "kind": "resultado",
        "detail": "={{ $json.state }}", "at_ms": "={{ Date.now() }}"}),
    respond("Responder ok", 1540, -160),
    dt("Evento erro", "insert", "orq_events", 1100, 40, columns={
        "mission_id": "={{ $json.mission_id }}",
        "kind": "={{ $json.kind }}", "detail": "={{ $json.motivo }}",
        "at_ms": "={{ Date.now() }}"}),
    respond("Responder erro", 1320, 40),
    respond("Responder noop", 880, 200),
], [("Webhook", "Buscar missao", 0), ("Buscar missao", "Validar resultado", 0),
    ("Validar resultado", "Gravar?", 0), ("Gravar?", "Sucesso?", 0),
    ("Gravar?", "Responder noop", 1), ("Sucesso?", "Fechar missao", 0),
    ("Sucesso?", "Evento erro", 1), ("Fechar missao", "Evento resultado", 0),
    ("Evento resultado", "Responder ok", 0),
    ("Evento erro", "Responder erro", 0)])

# 4) heartbeat + watchdog (webhook manual; schedule entra na migracao)
save("orq-heartbeat-watchdog", [
    webhook("orq/heartbeat"),
    dt("Todas missoes", "get", "orq_missions", 220, 0,
       conditions=[cond("mission_id", "isNotEmpty")], return_all=True),
    code("Decidir heartbeat", f"""
const body = {BODY};
const now = Date.now();
const rows = $input.all().map(i => i.json).filter(r => r.mission_id);
if (body.acao === 'watchdog') {{
  const vencidas = rows.filter(r => r.state === 'executando'
    && Number(r.lease_until) <= now);
  if (!vencidas.length)
    return [{{json: {{ok:true, devolvidas:[], gravar:false}}}}];
  return vencidas.map(r => ({{json: {{ok:true, gravar:true, watchdog:true,
    mission_id:r.mission_id, devolvidas:vencidas.map(v => v.mission_id)}}}}));
}}
const row = rows.find(r => r.mission_id === body.id);
if (!row || row.state !== 'executando')
  return [{{json: {{ok:false, motivo:'nao_executando', gravar:false}}}}];
if (Number(body.fencing) !== Number(row.fencing))
  return [{{json: {{ok:false, motivo:'fencing_velho', gravar:false}}}}];
return [{{json: {{ok:true, gravar:true, watchdog:false, mission_id:body.id,
  lease_until: now + (body.lease_s || 180) * 1000}}}}];
""", 440, 0),
    if_ok("Gravar?", 660, 0, "={{ $json.gravar }}"),
    if_ok("Watchdog?", 880, -80, "={{ $json.watchdog }}"),
    dt("Devolver a fila", "update", "orq_missions", 1100, -160,
       conditions=[cond("mission_id", "eq", "={{ $json.mission_id }}"),
                   cond("state", "eq", "executando")],
       columns={"state": "aguardando", "lease_until": 0}),
    dt("Evento watchdog", "insert", "orq_events", 1320, -160, columns={
        "mission_id": "={{ $json.mission_id }}",
        "kind": "watchdog_devolvida", "detail": "lease_vencido",
        "at_ms": "={{ Date.now() }}"}),
    respond("Responder watchdog", 1540, -160),
    dt("Renovar lease", "update", "orq_missions", 1100, 40,
       conditions=[cond("mission_id", "eq", "={{ $json.mission_id }}"),
                   cond("state", "eq", "executando")],
       columns={"lease_until": "={{ $json.lease_until }}"}),
    respond("Responder heartbeat", 1320, 40),
    respond("Responder noop", 880, 200),
], [("Webhook", "Todas missoes", 0),
    ("Todas missoes", "Decidir heartbeat", 0),
    ("Decidir heartbeat", "Gravar?", 0), ("Gravar?", "Watchdog?", 0),
    ("Gravar?", "Responder noop", 1),
    ("Watchdog?", "Devolver a fila", 0),
    ("Watchdog?", "Renovar lease", 1),
    ("Devolver a fila", "Evento watchdog", 0),
    ("Evento watchdog", "Responder watchdog", 0),
    ("Renovar lease", "Responder heartbeat", 0)])

# 5) gate humano (minimo)
save("orq-gate", [
    webhook("orq/gate"),
    dt("Buscar missao", "get", "orq_missions", 220, 0,
       conditions=[cond("mission_id", "eq", f"={{{{ {BODY}.id }}}}")]),
    code("Validar gate", f"""
const body = {BODY};
const row = $input.all().map(i => i.json).find(r => r.mission_id === body.id);
if (!row || !['em_revisao','gate_bruno'].includes(row.state))
  return [{{json: {{ok:false, motivo:'fora_de_gate', gravar:false}}}}];
return [{{json: {{ok:true, gravar:true, id:body.id, mission_id:body.id,
  state: body.aprovado ? 'concluida' : 'bloqueada',
  por: body.por || 'bruno'}}}}];
""", 440, 0),
    if_ok("Gravar?", 660, 0, "={{ $json.gravar }}"),
    dt("Aplicar gate", "update", "orq_missions", 880, -80,
       conditions=[cond("mission_id", "eq", "={{ $json.mission_id }}")],
       columns={"state": "={{ $json.state }}"}),
    dt("Evento gate", "insert", "orq_events", 1100, -80, columns={
        "mission_id": "={{ $json.mission_id }}", "kind": "gate",
        "detail": "={{ $json.state + ' por ' + $json.por }}",
        "at_ms": "={{ Date.now() }}"}),
    respond("Responder gate", 1320, -80),
    respond("Responder fora", 880, 120),
], [("Webhook", "Buscar missao", 0), ("Buscar missao", "Validar gate", 0),
    ("Validar gate", "Gravar?", 0), ("Gravar?", "Aplicar gate", 0),
    ("Gravar?", "Responder fora", 1), ("Aplicar gate", "Evento gate", 0),
    ("Evento gate", "Responder gate", 0)])

# 6) erro correlacionado (error workflow)
save("orq-erro-correlacionado", [
    node("Error Trigger", "n8n-nodes-base.errorTrigger", 1, {}, 0, 0),
    code("Correlacionar", """
const e = $input.first().json;
const exec = e.execution || {};
const wf = e.workflow || {};
return [{json: {
  mission_id: (exec.data && exec.data.mission_id) || '',
  kind: 'erro_correlacionado',
  detail: JSON.stringify({workflow: wf.name || '', workflow_id: wf.id || '',
    execution_id: exec.id || '', erro: (exec.error || {}).message || ''}),
  at_ms: Date.now()}}];
""", 220, 0),
    dt("Gravar evento erro", "insert", "orq_events", 440, 0, columns={
        "mission_id": "={{ $json.mission_id }}",
        "kind": "erro_correlacionado",
        "detail": "={{ $json.detail }}", "at_ms": "={{ $json.at_ms }}"}),
], [("Error Trigger", "Correlacionar", 0),
    ("Correlacionar", "Gravar evento erro", 0)])
