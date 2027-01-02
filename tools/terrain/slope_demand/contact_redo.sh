#!/bin/zsh
# Glacier contact again without the ice-sheet zeroing rule, then its tiles (2027-01-01). The first build is kept as contact_masked.
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; LOG=$ROOT/logs/contact_redo.log; RUN=/Volumes/Nunatak/terrain_build/slope_demand/globe_phi15_v1; PM=/Volumes/Nunatak/terrain_build/pmtiles
PY="nice -n 10 /opt/anaconda3/bin/python3 -W ignore"; cd $HERE; caffeinate -i -s -w $$ &
exec >> $LOG 2>&1; echo "== start $(date)"
[ -d $RUN/contact_masked ] || mv $RUN/contact $RUN/contact_masked
[ -f $PM/sdg_contact_masked.pmtiles ] || mv $PM/sdg_contact.pmtiles $PM/sdg_contact_masked.pmtiles
${=PY} globe_contact.py --out $RUN && echo "== contact ended $(date)" && ${=PY} globe_tiles.py contact && echo "== tiles ended $(date)" || echo "== FAILED $(date)"
