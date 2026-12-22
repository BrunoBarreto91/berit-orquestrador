# Contrato CADENCE x Plataforma Orquestrador — API v1

Fronteira: **CADENCE governa** gate, evidencia e excecao (metodo);
**a plataforma executa** fila e transporte (estado operacional).
Verdade do projeto continua nos repositorios; a plataforma nao
substitui Handoff/Walkthrough nem aprova gate.

## Transporte e autenticacao
- HTTP JSON, bind loopback por padrao; exposicao so via tunel
  autenticado (Tailscale) ou proxy com TLS — nunca publico direto.
- Header `X-Orq-Key: <key_id>.<segredo>`; chave escopada por
  cliente/projeto e por escopo (enqueue/claim/heartbeat/resultado/
  gate/read), guardada como hash SHA-256 (`orq_api_keys`), revogavel.
- Webhooks n8n mantem header auth proprio como segunda camada.

## API v1 (prefixo /v1)
| Rota | Escopo | Semantica |
|---|---|---|
| POST /v1/missoes | enqueue | enfileira; idempotente por Idempotency-Key |
| POST /v1/claim | claim | claim serial; devolve fencing token |
| POST /v1/missoes/{id}/heartbeat | heartbeat | renova lease com fencing |
| POST /v1/missoes/{id}/resultado | resultado | idempotente; fencing velho rejeitado |
| POST /v1/missoes/{id}/gate | gate | fecha missao em revisao (decisao humana) |
| GET /v1/missoes/{id} | read | estado |
| GET /v1/eventos?after={id} | read | outbox: entrega pelo menos uma vez |
| POST /v1/eventos/{id}/ack | read | confirma entrega (dedupe por id) |
| GET /v1/saude | — | liveness |
| GET /v1/pronto | — | readiness (Postgres + schema) |

## Garantias
- **Idempotency-Key obrigatoria** em escrita: mesma chave + mesmo
  corpo = mesma resposta; mesma chave + corpo diverso =
  `ORQ-409-007 idempotency_conflito`.
- **Fencing token** monotonico por missao; resultado/heartbeat com
  token velho = `ORQ-409-004 fencing_velho`, evento gravado.
- **Intent-before-effect**: intencao (claim/intent) persistida em
  Postgres antes de qualquer efeito externo (dispatch); efeito sem
  intent nao existe; reconciliacao le intent + resultado.
- **Outbox transacional**: evento na mesma transacao do estado;
  entrega pelo menos uma vez, consumidor dedupe por `id`.
- **Erros nomeados** com codigo estavel `ORQ-<http>-<seq>`
  (scripts/erros.py); motivo textual pode evoluir, codigo nao.
- **Schema versionado** (`orq_schema_version`, sql/migracoes/):
  mudanca aditiva em minor; quebra so em major com migracao e
  janela de compatibilidade declarada.
- **Backup/restore**: pg_dump diario do cluster + restore testado;
  estado operacional reconstruivel, verdade do projeto no Git.
- **Instalador agnostico**: `scripts/instalar.sh` instala dentro do
  projeto cliente (nunca clone da oficina), idempotente, falha
  nomeada, sem presumir pasta/cwd.

## Compatibilidade
Cliente v1 funciona contra plataforma v1.x. Deprecacao anunciada em
CHANGELOG com pelo menos uma minor de antecedencia.
