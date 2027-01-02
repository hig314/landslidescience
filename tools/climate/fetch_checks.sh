#!/bin/zsh
# Reference data for checking GPEX outside Alaska. Resumable.
#  - NOAA Atlas 14 10-day grids for Hawaii, the Southwest, the interior Northwest and Puerto Rico
#  - WorldClim 2.1 monthly precipitation, 30 arc-seconds (Fick & Hijmans 2017): the candidate global fine pattern
C=/Volumes/Nunatak/climate_src
for r in hi sw inw pr; do
  mkdir -p $C/atlas14_$r
  for T in 10 100 500; do
    f=$r${T}yr10da.zip
    [ -f $C/atlas14_$r/${f:r}.asc ] && continue
    curl -sSL --retry 3 -m 600 -o $C/atlas14_$r/$f https://hdsc.nws.noaa.gov/pub/hdsc/data/$r/$f && (cd $C/atlas14_$r && unzip -o -q $f) && echo ok $f
  done
done
mkdir -p $C/worldclim
for i in 1 2 3 4 5 6; do
  curl -L -C - --retry 5 --retry-delay 20 -sS -o $C/worldclim/wc2.1_30s_prec.zip https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_30s_prec.zip && break
  sleep 20
done
(cd $C/worldclim && unzip -o -q wc2.1_30s_prec.zip && ls -l | head -20)
