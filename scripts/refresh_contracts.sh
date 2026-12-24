#!/usr/bin/env bash
# Real-data contracts run on the owner's machine: load the awards published in
# the date range, then show stats. Honours LINKS_DB; a relative path is relative
# to the working directory. Stops at the first failure.
set -euo pipefail

if [ "$#" -ne 2 ]; then
    echo "usage: bash scripts/refresh_contracts.sh YYYY-MM-DD YYYY-MM-DD" >&2
    exit 2
fi

src="$(cd "$(dirname "${BASH_SOURCE[0]}")/../src" && pwd)"
export PYTHONPATH="$src${PYTHONPATH:+:$PYTHONPATH}"

python3 -m links load contracts --from "$1" --to "$2"
python3 -m links stats
