#!/bin/zsh
# GPEX v4 (Gruendemann et al. 2023, CC BY 4.0, doi 10.4121/12764429.v4): global
# precipitation return levels, 0.1 deg, 3 h to 10 days. Resumable.
D=/Volumes/Nunatak/climate_src/gpex
mkdir -p $D
U=https://opendap.4tu.nl/thredds/fileServer/data2/fig/12764429/4/GPEX.nc
for i in 1 2 3 4 5 6 7 8; do
  curl -L -C - --retry 5 --retry-delay 20 -sS -o $D/GPEX.nc $U && break
  sleep 30
done
ls -l $D/GPEX.nc
