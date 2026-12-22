# Berit Orquestrador

Plataforma de fila e transporte de missoes para agentes de
desenvolvimento: enfileirar, claim serial com fencing, heartbeat,
resultado idempotente, gate humano e eventos com entrega pelo
menos uma vez — sobre n8n + Postgres, sem exposicao publica.

**Maturidade honesta: v0.1.0.** Nucleo provado em campo (kill-test,
claim concorrente, executor real ponta a ponta) num ambiente
controlado; ainda nao e produto de prateleira: instalador e
contrato v1 estao aqui, operacao multi-cliente e suporte nao.

## Contrato (resumo)
API HTTP v1 versionada, autenticacao escopada por cliente/projeto,
Idempotency-Key obrigatoria, fencing token, intent-before-effect,
outbox transacional, erros nomeados com codigo estavel, schema
versionado com compatibilidade aditiva em minor. Quem governa
metodo/gate/evidencia e o sistema cliente (ex.: CADENCE); a
plataforma executa fila e transporte.

## Licenca
Apache-2.0. Nome e marca "Berit Orquestrador" reservados
(ver NOTICE).
