#!/usr/bin/env bash
# Instalador agnostico e idempotente. Uso: instalar.sh [prefixo]
# Falha nomeada, sem presumir cwd. Nao instala segredos: gera
# placeholders e instrui o provisionamento fora do Git.
set -euo pipefail
PREFIX="${1:-$HOME/.local/share/orquestrador-plataforma}"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
fail() { echo "INSTALACAO_FALHOU: $1" >&2; exit 1; }
command -v python3 >/dev/null || fail "python3 ausente"
command -v psql >/dev/null || fail "psql ausente (Postgres 16)"
mkdir -p "$PREFIX" || fail "sem permissao em $PREFIX"
for d in workflows sql systemd scripts docs; do
  mkdir -p "$PREFIX/$d"
  cp -a "$SRC/$d/." "$PREFIX/$d/"
done
echo "INSTALADO em $PREFIX"
echo "Proximo: provisionar segredos fora do Git (data/secrets.json 0600),"
echo "aplicar sql/migracoes em ordem e habilitar units systemd de systemd/."
