#!/usr/bin/env bash
# Пересобирает статичное демо и выкладывает его на хостинг по rsync.
# Использование:
#   DEPLOY_TARGET="user@host:/path/to/site/demo/pto/" bash tools/deploy_static_demo.sh
set -euo pipefail
cd "$(dirname "$0")/.."
: "${DEPLOY_TARGET:?Укажите DEPLOY_TARGET, например user@host:/path/to/site/demo/pto/}"
python3 tools/build_static_demo.py
rsync -az --delete site/ "$DEPLOY_TARGET"
echo "Готово: site/ → $DEPLOY_TARGET"
