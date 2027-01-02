#!/bin/zsh
# Second pass of the global run (globe_ice.py): the glacierised blocks again, with their ice taken off.
#   globe_ice.sh start    waits until the first pass (globe.sh) has done every block, then runs; resumes after a pause (run it in the background)
#   globe_ice.sh pause | status
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; export SD_PHI=${PHI:-15}; NAME=globe_phi${SD_PHI}_v1; VOL=/Volumes/Nunatak; D=$VOL/terrain_build/slope_demand/$NAME
LOG=$ROOT/logs/slope_demand_${NAME}_ice.log; PIDF=$ROOT/logs/slope_demand_${NAME}_ice.pid; W=${WORKERS:-7}
N=$(python3 -c "import json;print(len(json.load(open('$HERE/tables/globe_layout.json'))))")
alive() { [ -f $PIDF ] && kill -0 $(<$PIDF) 2>/dev/null }
tree() { for c in $(pgrep -P $1); do tree $c; done; echo $1 }
case $1 in
start)
  alive && { echo "already running ($(<$PIDF))"; exit 1 }
  echo $$ > $PIDF; cd $HERE; caffeinate -i -s -w $$ &
  exec >> $LOG 2>&1; echo "== start $(date); waiting for the first pass"
  until [ -f $D/done.txt ] && [ $(wc -l < $D/done.txt) -ge $N ] && [ ! -f $ROOT/logs/slope_demand_$NAME.pid ]; do sleep 120; done
  echo "== first pass complete $(date)"
  nice -n 10 /opt/anaconda3/bin/python3 -W ignore globe_ice.py --out $D --workers $W; echo "== ended $(date)"; rm -f $PIDF ;;
pause)
  if alive; then p=($(tree $(<$PIDF))); kill $p 2>/dev/null; sleep 3; kill -9 $p 2>/dev/null; echo "== paused $(date)" >> $LOG; echo paused; else echo "not running"; fi; rm -f $PIDF ;;
status)
  alive && echo "running or waiting" || echo "not running"; [ -f $D/ice/done.txt ] && echo "looked at $(wc -l < $D/ice/done.txt): $(awk '{print $4}' $D/ice/done.txt | sort | uniq -c | tr '\n' ' ')"; tail -1 $LOG 2>/dev/null ;;
*) sed -n 2,5p $0 ;;
esac
