# Codigos de erro estaveis da API v1 (contrato: codigo nunca muda de
# significado; novos codigos sao aditivos em minor).
ERROR_CODES = {
    "serial_ocupado": ("ORQ-409-001", 409),
    "claim_perdido": ("ORQ-409-002", 409),
    "fila_vazia": ("ORQ-409-003", 409),
    "fencing_velho": ("ORQ-409-004", 409),
    "resultado_divergente": ("ORQ-409-005", 409),
    "missao_desconhecida": ("ORQ-404-001", 404),
    "gate_estado_invalido": ("ORQ-409-006", 409),
    "sem_autorizacao": ("ORQ-403-001", 403),
    "idempotency_key_ausente": ("ORQ-400-001", 400),
    "idempotency_conflito": ("ORQ-409-007", 409),
}
def decorate(resp):
    if isinstance(resp, dict) and resp.get("ok") is False:
        motivo = resp.get("motivo", "")
        code, http = ERROR_CODES.get(motivo, ("ORQ-500-001", 500))
        return http, {**resp, "erro": {"codigo": code, "motivo": motivo}}
    return 200, resp
