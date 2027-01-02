#!/bin/zsh
# Rebuild the landform statistics on correctly placed terrain (statewide.block_dem was 1.5 km east until 2026-12-29):
# blocks -> mosaic -> 160 m averages -> overlays -> analysis axes -> landslide values. Dev only; production keeps the old
# archives until Hig has looked.     rebuild.sh start | pause | status      (start waits for the slope-demand run to end)
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; VOL=/Volumes/Nunatak; D=$VOL/terrain_build/landform/state_v2; PM=$VOL/permafrost_build/pmtiles
LOG=$ROOT/logs/landform_rebuild.log; PIDF=$ROOT/logs/landform_rebuild.pid; W=${WORKERS:-4}
py() { nice -n 10 /opt/anaconda3/bin/python3 -W ignore "$@" }
alive() { [ -f $PIDF ] && kill -0 $(<$PIDF) 2>/dev/null }
tree() { for c in $(pgrep -P $1); do tree $c; done; echo $1 }
once() { local m=$D/steps/$1; shift; [ -f $m ] && return 0; echo "== ${m:t} $(date +%T)"; "$@" && touch $m || { echo "FAILED ${m:t}"; exit 1 } }
avg() { for k in ridge_R500 ridge_n500 valley_F; do gdal_translate -q -r average -outsize 25% 25% -co COMPRESS=DEFLATE -co PREDICTOR=3 -co TILED=YES $D/$k.vrt $D/${k}_160m.tif || return 1; done }
bake() { mkdir -p $PM/misplaced_20261229; [ -f $PM/misplaced_20261229/$1.pmtiles ] || cp $PM/$1.pmtiles $PM/misplaced_20261229/
         BAKE_FMT=webp py $ROOT/tools/permafrost/bake_overlay.py $1 $D/$2_160m.tif $HERE/$3 9 "$4" && cp $PM/$1.pmtiles $ROOT/data/overlays/ }
site() { docker exec landslidescience-web-1 python manage.py collectstatic --noinput > /dev/null && docker restart landslidescience-web-1 }
case $1 in
start)
  [ -d $VOL/terrain_src ] || { echo "Nunatak is not mounted"; exit 1 }
  alive && { echo "already running"; exit 1 }
  echo $$ > $PIDF; mkdir -p $D/steps $D/blocks; caffeinate -i -s -w $$ &
  exec >> $LOG 2>&1; echo "== start $(date)"
  while [ -f $ROOT/logs/slope_demand_phi15_v2.pid ] && kill -0 $(<$ROOT/logs/slope_demand_phi15_v2.pid) 2>/dev/null; do sleep 30; done
  cd $HERE
  once blocks py landform_state.py --out $D --workers $W
  [ $(wc -l < $D/done.txt) -ge 877 ] || { rm -f $D/steps/blocks; echo "FAILED blocks missing: $(wc -l < $D/done.txt)"; exit 1 }
  once mosaic py landform_state.py --out $D --mosaic
  once avg avg
  once bake_r bake lf_ridge_r500 ridge_R500 color_ridge_R.txt "Ridge radius, 500 m disc"
  once bake_n bake lf_ridge_n500 ridge_n500 color_ridge_n.txt "Ridge scale exponent n"
  once bake_f bake lf_valley_f valley_F color_valley_F.txt "Valley fall across the floor"
  once cube py $ROOT/tools/analysis/build_quantity_cube.py ridge_r500 ridge_n500 valley_f
  once sample py $ROOT/tools/analysis/sample_quantities.py ridge_r500 ridge_n500 valley_f
  once site site
  echo "== ALL DONE $(date)"; rm -f $PIDF ;;
pause)
  if alive; then p=($(tree $(<$PIDF))); kill $p 2>/dev/null; sleep 3; kill -9 $p 2>/dev/null; echo "== paused $(date)" >> $LOG; echo paused; else echo "not running"; fi; rm -f $PIDF ;;
status)
  alive && echo running || echo "not running"; [ -f $D/done.txt ] && echo "blocks $(wc -l < $D/done.txt) of 877"; echo "steps done: $(ls $D/steps 2>/dev/null | tr '\n' ' ')"; tail -2 $LOG 2>/dev/null ;;
*) sed -n 2,4p $0 ;;
esac
