#!/bin/sh
# The sea mask, then the global slope bake with it, then the archive
# (2026-12-25). Resumable: the mask passes are quick and simply run again;
# the bake skips finished blocks. A NEW archive name: the first bake is on R2
# and being read by range, so its object must not be replaced in place.
set -eu
cd "$(dirname "$0")"
export WATER_BUILD=/Volumes/Nunatak/terrain_build/water_mask
export SLOPE_BUILD=/Volumes/Nunatak/terrain_build/slope_global_v2
export SLOPE_NAME=sp_slope_60_global_v2
W=${WORKERS:-8}
say() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }
if [ ! -f "$WATER_BUILD/done" ]; then
  say "mask: label"; /opt/anaconda3/bin/python water_mask_global.py --label --workers "$W"
  say "mask: stitch"; /opt/anaconda3/bin/python water_mask_global.py --stitch
  say "mask: write"; /opt/anaconda3/bin/python water_mask_global.py --write --workers "$W"
  touch "$WATER_BUILD/done"
fi
say "bake"; /opt/anaconda3/bin/python bake_slope_global.py --workers "$W"
say "pack"; /opt/anaconda3/bin/python bake_slope_global.py --pack --dest /Volumes/Nunatak/terrain_build/pmtiles
say "done: $(ls -la /Volumes/Nunatak/terrain_build/pmtiles/$SLOPE_NAME.pmtiles)"
