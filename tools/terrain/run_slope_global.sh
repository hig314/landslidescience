#!/bin/bash
# The whole planet's 60 m slope picture: bake (resumable), top levels, pack.
#   nohup caffeinate -i -s tools/terrain/run_slope_global.sh > /Volumes/Nunatak/terrain_build/run_slope_global.log 2>&1 &
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
say() { echo "[$(date '+%F %T')] $*"; }
say "bake"
/opt/anaconda3/bin/python3 -W ignore tools/terrain/bake_slope_global.py --workers "${WORKERS:-8}" || { say "bake stopped ($?)"; exit 1; }
say "pack"
/opt/anaconda3/bin/python3 -W ignore tools/terrain/bake_slope_global.py --pack || { say "pack failed ($?)"; exit 2; }
say "done: $(ls -la /Volumes/Nunatak/terrain_build/pmtiles/sp_slope_60_global.pmtiles)"
