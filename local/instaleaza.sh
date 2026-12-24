#!/bin/bash
# Instalare pe Mac, o singură dată. Rulează din folderul proiectului: bash local/instaleaza.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PY=""
for cand in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
    PY="$cand"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Am nevoie de Python 3.10 sau mai nou."
  echo "Instalează-l de pe https://www.python.org/downloads/macos/ (sau: brew install python@3.12), apoi rulează din nou."
  exit 1
fi
echo "Folosesc $($PY --version)"

"$PY" -m venv .venv
source .venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements-local.txt -q
python -m playwright install chromium

if [ ! -f .env ]; then
  cp local/env.exemplu .env
  echo
  echo "Am creat fișierul .env. Deschide-l și pune TG_TOKEN și TG_CHAT_ID (aceleași ca în GitHub Secrets):"
  echo "    open -e .env"
fi
chmod +x local/ruleaza.sh local/programeaza.sh
echo
echo "Gata. Prima rulare (deschide o fereastră de browser):  bash local/ruleaza.sh"
