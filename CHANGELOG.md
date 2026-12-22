# Changelog
## v0.1.0 — 2026-12-22
- Plataforma n8n + Postgres (fonte da verdade), systemd nativo.
- Claim serial transacional com fencing; resultado idempotente.
- Webhook header auth; perdedor de claim com motivo nomeado 409.
- Contrato API v1: outbox, idempotency-key, chaves escopadas,
  codigos de erro estaveis, schema versionado.
- Kill-test e executor real ponta a ponta provados.
