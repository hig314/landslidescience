#!/bin/zsh
# pf_run.sh NAME : the path-face experiment on one build, two rounds (exploratory, 2026-11-27)
cd /Volumes/Nunatak/glacier_s1_build/queue
export PFNAME=$1
PY=(/opt/anaconda3/bin/python -I)
$PY[@] pathface.py train && $PY[@] pathface.py path && $PY[@] pathface.py train && $PY[@] pathface.py path && $PY[@] pf_sheet.py
echo finished
