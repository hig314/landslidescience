#!/bin/zsh
# Tiles of the global layers (Hig, 2027-01-01): Alaska contact first, then the world. tiles.sh start | pause | status
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; LOG=$ROOT/logs/globe_tiles.log; PIDF=$ROOT/logs/globe_tiles.pid; PY="nice -n 10 /opt/anaconda3/bin/python3 -W ignore"; PM=/Volumes/Nunatak/terrain_build/pmtiles; PB=/Volumes/Nunatak/permafrost_build; T=$PB/global/tiles_src
alive() { [ -f $PIDF ] && kill -0 $(<$PIDF) 2>/dev/null }
tree() { for c in $(pgrep -P $1); do tree $c; done; echo $1 }
step() { [ -f $PM/.done_$1 ] && return 0; echo "== $1 start $(date)"; shift; "$@" && touch $PM/.done_$STEP && echo "== $STEP ended $(date)" || echo "== $STEP FAILED $(date)" }
case $1 in
start)
  alive && { echo "already running ($(<$PIDF))"; exit 1 }
  echo $$ > $PIDF; cd $HERE; caffeinate -i -s -w $$ &
  exec >> $LOG 2>&1; echo "== start $(date)"; mkdir -p $T
  STEP=ak_contact_tiles; step $STEP ${=PY} globe_tiles.py contact --alaska --z 10 --id sd_contact
  STEP=ak_contact_grid;  step $STEP ${=PY} contact_alaska.py
  STEP=contact;          step $STEP ${=PY} globe_tiles.py contact
  STEP=sd;               step $STEP ${=PY} globe_tiles.py sd
  STEP=pf;               step $STEP ${=PY} globe_tiles.py pf
  for k in maat:MAAT_MEAN:pf_color_maat_global.txt pzi:PZI:pf_color_pzi.txt; do
    a=(${(s/:/)k}); gdal_translate -q -of VRT -a_srs EPSG:4326 -projwin -180 85 180 -60 /Volumes/Nunatak/permafrost_src/gruber/$a[2].flt $T/$a[1].vrt
    STEP=pfg_$a[1]; BAKE_MINZOOM=0 BAKE_FMT=webp step $STEP ${=PY} $ROOT/tools/permafrost/bake_overlay.py pfg_$a[1] $T/$a[1].vrt $ROOT/tools/permafrost/$a[3] 8 "Gruber 2012 $a[2], global 1 km"
  done
  for k in t10:1 t500g:4 t500:5; do
    a=(${(s/:/)k}); gdal_translate -q -of VRT -b $a[2] -projwin -180 85 180 -58 /Volumes/Nunatak/climate_build/gpex_global/gpex_10d.tif $T/gpex_$a[1].vrt
    STEP=clg_gpex_$a[1]; BAKE_MINZOOM=0 BAKE_FMT=webp step $STEP ${=PY} $ROOT/tools/permafrost/bake_overlay.py clg_gpex_$a[1] $T/gpex_$a[1].vrt $ROOT/tools/climate/cl_color_p10d.txt 6 "GPEX 10-day $a[1], global"
  done
  STEP=sd2;              step $STEP ${=PY} globe_tiles.py sd2
  for k in t10:1 t500:3; do                                   # PXR-2 whole globe, Antarctica included (Hig, 2027-01-01: both products bare, side by side)
    a=(${(s/:/)k}); gdal_translate -q -of VRT -b $a[2] -projwin -180 85 180 -85 /Volumes/Nunatak/climate_build/pxr/pxr_10d.tif $T/pxr_$a[1].vrt
    STEP=clg_pxr_$a[1]; BAKE_MINZOOM=0 BAKE_FMT=webp step $STEP ${=PY} $ROOT/tools/permafrost/bake_overlay.py clg_pxr_$a[1] $T/pxr_$a[1].vrt $ROOT/tools/climate/cl_color_p10d.txt 6 "PXR-2 10-day $a[1], global"
  done
  echo "== ended $(date)"; rm -f $PIDF ;;
pause)
  if alive; then p=($(tree $(<$PIDF))); kill $p 2>/dev/null; sleep 3; kill -9 $p 2>/dev/null; echo "== paused $(date)" >> $LOG; echo paused; else echo "not running"; fi; rm -f $PIDF ;;
status)
  alive && echo "running" || echo "not running"; grep '^==' $LOG 2>/dev/null | tail -6; tail -2 $LOG 2>/dev/null ;;
*) sed -n 2p $0 ;;
esac
