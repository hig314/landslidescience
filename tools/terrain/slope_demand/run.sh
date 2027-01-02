#!/bin/zsh
# The statewide run, from terrain to overlays, axes and audit. It can be paused at any moment and started again.
#   run.sh start     carry on from wherever it stopped (long; run it in the background)
#   run.sh pause     stop it, then say whether anything still has files open on Nunatak
#   run.sh status
# PHI=20 zsh run.sh start   does the same at another friction angle (demand and size only, names sd20_*, own folder and log).
# A pause loses only what is in hand: the blocks being computed (about a minute), one overlay's bake, or one audit square.
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; export SD_PHI=${PHI:-15}; [ $SD_PHI = 15 ] && { NAME=phi15_v2; export SD_PREFIX=sd } || { NAME=phi${SD_PHI}_v1; export SD_PREFIX=sd$SD_PHI }; P=$SD_PREFIX; VOL=/Volumes/Nunatak; D=$VOL/terrain_build/slope_demand/$NAME
LOG=$ROOT/logs/slope_demand_$NAME.log; PIDF=$ROOT/logs/slope_demand_$NAME.pid; W=${WORKERS:-7}; mkdir -p $ROOT/logs
py() { nice -n 10 /opt/anaconda3/bin/python3 -W ignore "$@" }
alive() { [ -f $PIDF ] && kill -0 $(<$PIDF) 2>/dev/null }
tree() { for c in $(pgrep -P $1); do tree $c; done; echo $1 }
once() { local m=$D/steps/$1; shift; [ -f $m ] && return 0; echo "== ${m:t} $(date +%T)"; "$@" && touch $m || { echo "FAILED ${m:t}"; exit 1 } }
overlay() { py bake.py $D $1 && cp $VOL/terrain_build/pmtiles/$2.pmtiles $ROOT/data/overlays/ }
case $1 in
start)
  [ -d $VOL/terrain_src ] || { echo "Nunatak is not mounted"; exit 1 }
  alive && { echo "already running ($(<$PIDF))"; exit 1 }
  echo $$ > $PIDF; cd $HERE; mkdir -p $D/steps; caffeinate -i -s -w $$ &
  exec >> $LOG 2>&1; echo "== start $(date)"
  once grids py state.py --out $D --workers $W
  [ $(wc -l < $D/done.txt) -ge 877 ] || { rm -f $D/steps/grids; echo "FAILED blocks missing"; exit 1 }
  once mosaic py state.py --out $D --mosaic
  once bake_demand overlay demand ${P}_demand
  once bake_size overlay logv ${P}_size
  Q=(${P}_demand ${P}_size)
  if [ $SD_PHI = 15 ]; then
    once bake_slope overlay slope sd_slope
    once bake_kappa overlay kappa sd_kappa
    Q+=(sd_slope sd_kappa)
  fi
  once cube py $ROOT/tools/analysis/build_quantity_cube.py $Q
  once sample py $ROOT/tools/analysis/sample_quantities.py $Q
  once audit py audit.py $D 12
  [ $SD_PHI = 15 ] && once bed py bed.py spire_stelias stelias spire_fairweather
  once site zsh -c 'docker exec landslidescience-web-1 python manage.py collectstatic --noinput > /dev/null && docker restart landslidescience-web-1'
  echo "== ALL DONE $(date)"; rm -f $PIDF ;;
pause)
  if alive; then p=($(tree $(<$PIDF))); kill $p 2>/dev/null; for i in {1..20}; do kill -0 $p 2>/dev/null || break; sleep .5; done; kill -9 $p 2>/dev/null; echo "== paused $(date)" >> $LOG; echo paused; else echo "not running"; fi
  rm -f $PIDF; sleep 1; o=$(lsof $VOL 2>/dev/null | tail -n +2 | awk '{print $1, $2}' | sort | uniq -c)
  [ -z "$o" ] && echo "no files open on Nunatak" || { echo "still open on Nunatak (count, program, pid):"; echo "$o" } ;;
status)
  alive && echo "running" || echo "not running"
  [ -d $D ] && echo "blocks $(wc -l < $D/done.txt) of 877; steps done: $(ls $D/steps 2>/dev/null | tr '\n' ' ')"; tail -2 $LOG 2>/dev/null ;;
*) sed -n 2,6p $0 ;;
esac
