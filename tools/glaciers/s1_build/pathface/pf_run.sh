#!/bin/zsh
# pf_run.sh NAME MINRUN : the path-face experiment on one build, two rounds (exploratory, 2026-11-27)
cd /Volumes/Nunatak/glacier_s1_build/queue
export PFNAME=$1 PFMINRUN=$2
PY=(/opt/anaconda3/bin/python -I)
$PY[@] pf_crop.py $1 && $PY[@] pathface.py train && $PY[@] pathface.py path && $PY[@] pathface.py train && $PY[@] pathface.py path && $PY[@] pf_sheet.py $2
echo finished
