#!/bin/zsh
# The companion layers of the global slope demand run, queued behind it (Hig, 2026-12-31):
#   1 glacier contact   globe_rock.py (Alaska and western Canada with the ice as rock), then globe_contact.py (the difference)
#   2 permafrost        tools/permafrost/global_elev30.py (the fine terrain on Gruber's cells; the lapse fit is already done)
#   3 precipitation     tools/climate/gpex_global.py (GPEX 10-day levels and the optional fine factor)
#   companions.sh start    waits for BOTH passes of the run (globe.sh, globe_ice.sh), then runs the three; every step resumes
#   companions.sh pause | status
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; export SD_PHI=${PHI:-15}; NAME=globe_phi${SD_PHI}_v1; VOL=/Volumes/Nunatak; D=$VOL/terrain_build/slope_demand/$NAME
LOG=$ROOT/logs/slope_demand_${NAME}_companions.log; PIDF=$ROOT/logs/slope_demand_${NAME}_companions.pid; W=${WORKERS:-7}; PY="nice -n 10 /opt/anaconda3/bin/python3 -W ignore"
N=$(python3 -c "import json;print(len(json.load(open('$HERE/tables/globe_layout.json'))))")
alive() { [ -f $PIDF ] && kill -0 $(<$PIDF) 2>/dev/null }
tree() { for c in $(pgrep -P $1); do tree $c; done; echo $1 }
case $1 in
start)
  alive && { echo "already running ($(<$PIDF))"; exit 1 }
  echo $$ > $PIDF; cd $HERE; caffeinate -i -s -w $$ &
  exec >> $LOG 2>&1; echo "== start $(date); waiting for both passes"
  # the ice pass is over when its log says so after the first pass completed, and neither has a pid file
  until [ -f $D/done.txt ] && [ $(wc -l < $D/done.txt) -ge $N ] && [ ! -f $ROOT/logs/slope_demand_$NAME.pid ] && [ ! -f $ROOT/logs/slope_demand_${NAME}_ice.pid ] && tail -1 $ROOT/logs/slope_demand_${NAME}_ice.log | grep -q '^== ended'; do sleep 120; done
  echo "== both passes complete $(date)"
  ${=PY} globe_rock.py --out $D --workers $W && echo "== rock pass ended $(date)" &&
  ${=PY} globe_contact.py --out $D --workers $W && echo "== contact ended $(date)"
  ${=PY} $ROOT/tools/permafrost/global_elev30.py && ${=PY} $ROOT/tools/permafrost/global_elev30.py --check; echo "== permafrost ended $(date)"
  ${=PY} $ROOT/tools/climate/gpex_global.py; echo "== precipitation ended $(date)"
  echo "== ended $(date)"; rm -f $PIDF ;;
pause)
  if alive; then p=($(tree $(<$PIDF))); kill $p 2>/dev/null; sleep 3; kill -9 $p 2>/dev/null; echo "== paused $(date)" >> $LOG; echo paused; else echo "not running"; fi; rm -f $PIDF ;;
status)
  alive && echo "running or waiting" || echo "not running"
  for k in rock contact; do [ -f $D/$k/done.txt ] && echo "$k: $(wc -l < $D/$k/done.txt) blocks: $(awk '{print $4}' $D/$k/done.txt | sort | uniq -c | tr '\n' ' ')"; done
  grep '^==' $LOG 2>/dev/null | tail -4; tail -1 $LOG 2>/dev/null ;;
*) sed -n 2,8p $0 ;;
esac
