#!/bin/zsh
# One-off, 2027-01-01: the small global archives again from zoom 0 (and the cell-by-cell GPEX 500-year level, new).
export PATH=/opt/homebrew/bin:$PATH
HERE=${0:A:h}; ROOT=${HERE:h:h:h}; PY=/opt/anaconda3/bin/python3; T=/Volumes/Nunatak/permafrost_build/global/tiles_src; export BAKE_MINZOOM=0 BAKE_FMT=webp
for k in maat:MAAT_MEAN:pf_color_maat_global.txt pzi:PZI:pf_color_pzi.txt; do a=(${(s/:/)k}); $PY -W ignore $ROOT/tools/permafrost/bake_overlay.py pfg_$a[1] $T/$a[1].vrt $ROOT/tools/permafrost/$a[3] 8 "Gruber 2012 $a[2], global 1 km" || exit 1; done
for k in t10:1 t500g:4 t500:5; do a=(${(s/:/)k}); gdal_translate -q -of VRT -b $a[2] -projwin -180 85 180 -58 /Volumes/Nunatak/climate_build/gpex_global/gpex_10d.tif $T/gpex_$a[1].vrt
  $PY -W ignore $ROOT/tools/permafrost/bake_overlay.py clg_gpex_$a[1] $T/gpex_$a[1].vrt $ROOT/tools/climate/cl_color_p10d.txt 6 "GPEX 10-day $a[1], global" || exit 1; done
for k in t10 t500; do $PY -W ignore $ROOT/tools/permafrost/bake_overlay.py clg_pxr_$k $T/pxr_$k.vrt $ROOT/tools/climate/cl_color_p10d.txt 6 "PXR-2 10-day $k, global" || exit 1; done
cp /Volumes/Nunatak/permafrost_build/pmtiles/{pfg_maat,pfg_pzi,clg_gpex_t10,clg_gpex_t500g,clg_gpex_t500,clg_pxr_t10,clg_pxr_t500}.pmtiles $ROOT/data/overlays/ && echo ALLDONE
