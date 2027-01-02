#!/bin/zsh
# Beds for the global run's second pass (Hig approved 2026-12-29). Safe to run again: curl resumes each file.
#   IceBoost v2.0 glacier-complex products, RGI 7 (Zenodo record 21220985), the 17 regions not already in data/iceboost/raw: about 1.3 GB
#   ETOPO 2022 60 arc-second bedrock grid (NOAA NCEI): 478 MB, for the Greenland and Antarctic ice sheets
I=/Volumes/Nunatak/terrain_src/iceboost_v2; E=/Volumes/Nunatak/terrain_src/etopo2022; mkdir -p $I
for r in 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19; do
  [ -f $I/rgi$r.ok ] && continue
  curl -sS -L -C - --retry 5 --retry-delay 20 -A "curl/8" -o $I/rgi$r.zip "https://zenodo.org/api/records/21220985/files/rgi$r.zip/content" && unzip -tq $I/rgi$r.zip > /dev/null && touch $I/rgi$r.ok && echo "rgi$r ok $(du -h $I/rgi$r.zip | cut -f1)" || echo "rgi$r FAILED"
done
[ -f $E/bed.ok ] || { curl -sS -L -C - --retry 5 --retry-delay 20 -A "curl/8" -o $E/ETOPO_2022_v1_60s_N90W180_bed.tif "https://www.ngdc.noaa.gov/mgg/global/relief/ETOPO2022/data/60s/60s_bed_elev_gtif/ETOPO_2022_v1_60s_N90W180_bed.tif" && /opt/homebrew/bin/gdalinfo $E/ETOPO_2022_v1_60s_N90W180_bed.tif > /dev/null && touch $E/bed.ok && echo "etopo bed ok" || echo "etopo bed FAILED" }
echo done
