#!/usr/bin/env bash
# Backup consistente do banco + docs. Agende no cron:  0 2 * * * /opt/portal/deploy/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
DEST="${1:-./backups}"; mkdir -p "$DEST"
STAMP=$(date +%F_%H%M)
python - <<PY
import sqlite3
src = sqlite3.connect("data/portal.db"); dst = sqlite3.connect("$DEST/portal_$STAMP.db")
src.backup(dst); dst.close(); src.close()
PY
tar czf "$DEST/docs_$STAMP.tar.gz" docs/
find "$DEST" -type f -mtime +30 -delete   # retenção de 30 dias
echo "Backup em $DEST"
