#!/bin/zsh
# The global run of slope demand (globe.py). It can be paused at any moment and started again; a pause loses the blocks in hand.
#   globe.sh start     carry on from wherever it stopped (days; run it in the background)
#   globe.sh pause     stop it, then say whether anything still has files open on Nunatak
#   globe.sh status
# PHI=20 zsh globe.sh start   another friction angle, in its own folder. WORKERS=4 to leave more of the machine free.
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; export SD_PHI=${PHI:-15}; NAME=globe_phi${SD_PHI}_v1; VOL=/Volumes/Nunatak; D=$VOL/terrain_build/slope_demand/$NAME
LOG=$ROOT/logs/slope_demand_$NAME.log; PIDF=$ROOT/logs/slope_demand_$NAME.pid; W=${WORKERS:-7}; mkdir -p $ROOT/logs
alive() { [ -f $PIDF ] && kill -0 $(<$PIDF) 2>/dev/null }
tree() { for c in $(pgrep -P $1); do tree $c; done; echo $1 }
case $1 in
start)
  [ -d $VOL/terrain_src ] || { echo "Nunatak is not mounted"; exit 1 }
  alive && { echo "already running ($(<$PIDF))"; exit 1 }
  echo $$ > $PIDF; cd $HERE; caffeinate -i -s -w $$ &
  exec >> $LOG 2>&1; echo "== start $(date)"
  nice -n 10 /opt/anaconda3/bin/python3 -W ignore globe.py --out $D --workers $W; echo "== ended $(date)"; rm -f $PIDF ;;
pause)
  if alive; then p=($(tree $(<$PIDF))); kill $p 2>/dev/null; for i in {1..20}; do kill -0 $p 2>/dev/null || break; sleep .5; done; kill -9 $p 2>/dev/null; echo "== paused $(date)" >> $LOG; echo paused; else echo "not running"; fi
  rm -f $PIDF; sleep 1; o=$(lsof $VOL 2>/dev/null | tail -n +2 | awk '{print $1, $2}' | sort | uniq -c)
  [ -z "$o" ] && echo "no files open on Nunatak" || { echo "still open on Nunatak (count, program, pid):"; echo "$o" } ;;
status)
  alive && echo "running" || echo "not running"
  [ -f $D/done.txt ] && echo "blocks $(wc -l < $D/done.txt) of $(python3 -c "import json;print(len(json.load(open('$HERE/tables/globe_layout.json'))))"): $(awk '{print $4}' $D/done.txt | sort | uniq -c | tr '\n' ' ')"
  grep -c FAILED $LOG 2>/dev/null | sed 's/^/failed lines in the log: /'; du -sh $D 2>/dev/null; tail -1 $LOG 2>/dev/null ;;
*) sed -n 2,6p $0 ;;
esac
