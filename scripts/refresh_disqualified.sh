#!/usr/bin/env bash
# Real-data disqualification run on the owner's machine: load officers, load
# disqualifications, write the report (to OUT_DIR, default reports), then show
# stats. Needs COMPANIES_HOUSE_API_KEY. Honours LINKS_DB and LINKS_DATA;
# relative paths are relative to the working directory. Stops at the first
# failure.
set -euo pipefail

if [ "$#" -gt 1 ]; then
    echo "usage: bash scripts/refresh_disqualified.sh [OUT_DIR]" >&2
    exit 2
fi
out="${1:-reports}"

src="$(cd "$(dirname "${BASH_SOURCE[0]}")/../src" && pwd)"
export PYTHONPATH="$src${PYTHONPATH:+:$PYTHONPATH}"

python3 -m links load officers
python3 -m links load disqualifications
python3 -m links report disqualified --out "$out"
python3 -m links stats
