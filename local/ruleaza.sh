#!/bin/bash
# Rulează sursele locale (OLX, Lajumate, Imobiliare.ro) în browser și urcă starea pe GitHub.
# Manual:     bash local/ruleaza.sh            (oricând; parametrii suplimentari merg mai departe,
#                                               de ex. --dry-run sau --doar olx)
# Programat:  launchd îl pornește cu --programat (o dată pe zi), vezi local/programeaza.sh
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p local/logs
LOG="local/logs/$(date +%F_%H%M).log"
exec > >(tee -a "$LOG") 2>&1

if [ ! -d .venv ]; then echo "Rulează întâi: bash local/instaleaza.sh"; exit 1; fi
source .venv/bin/activate

# 1. Aduce state.json de la GitHub (ce a trimis deja rularea zilnică), ca să nu primești dubluri.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git pull --rebase --autostash -q || echo "Atenție: git pull a eșuat; continui cu ce am local."
fi

# 2. Rularea propriu-zisă.
python -m chirii --local "$@"
RC=$?

# 3. Urcă state_local.json, ca rularea de pe GitHub să știe ce ai primit de aici.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1 && [ -f state_local.json ]; then
  git add state_local.json
  if ! git diff --cached --quiet; then
    git commit -qm "stare locala $(date +%F)" && (git push -q || echo "Atenție: git push a eșuat; încerc data viitoare.")
  fi
fi
exit $RC
