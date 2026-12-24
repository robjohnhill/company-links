#!/usr/bin/env bash
# Monthly real-data run on the owner's machine: download the newest snapshot,
# load the newest zip in the raw directory, re-link suppliers, then show stats.
# Honours LINKS_DB and LINKS_DATA; relative paths are relative to the working
# directory. Stops at the first failure.
set -euo pipefail

src="$(cd "$(dirname "${BASH_SOURCE[0]}")/../src" && pwd)"
export PYTHONPATH="$src${PYTHONPATH:+:$PYTHONPATH}"
raw="${LINKS_DATA:-data/raw}"

python3 -m links download companies

# Glob results are sorted, so the last match has the latest date.
newest=""
for zip in "$raw"/BasicCompanyDataAsOneFile-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].zip; do
    [ -f "$zip" ] && newest="$zip"
done
if [ -z "$newest" ]; then
    echo "error: no BasicCompanyDataAsOneFile zip in $raw" >&2
    exit 1
fi

python3 -m links load companies --file "$newest"
python3 -m links link suppliers
python3 -m links stats
