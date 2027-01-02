#!/bin/zsh
# SCOOPS references for the geometric method: phi 20, every volume >= 1.07e7 m3 (the 50 m grid's floor),
# 20 km cores. The size-free search of scoops_dev/vlevels.py; output multi_pilot/vlev_<site>_g7/.
# Sites: the three test sites and five envelope windows of scoops/README.md, chosen without landslide information;
# then spire-like and mesa-like ground from find_forms.py (terrain alone; Kichatna and Arrigetch added by name as known spires).
cd "$(dirname "$0")/../scoops_dev" || exit 1
W=${1:-6}
for s in chugach=-148.81,61.38 talkeetna=-148.10790,61.99785 chena=-146.10225,65.07391 coast=-135.6072,59.2779 \
         stelias=-141.5778,60.3569 kodiak=-153.2389,57.5068 alaskarange=-150.5,63.1 brooks=-151,68 \
         spire_fairweather=-137.2426,58.7372 spire_stelias=-140.8999,60.2935 spire_kichatna=-152.75,62.42 spire_arrigetch=-154.2,67.41 \
         mesa_edziza=-129.5216,57.5641 mesa_spectrum=-130.7444,57.5114 mesa_wrangell=-143.8435,62.2169 mesa_stlawrence=-171.6824,63.3770 debauch=-159.8781,64.5175; do
  n=${s%%=*}; at=${s#*=}
  [ -f /Volumes/Nunatak/terrain_build/scoops_state/multi_pilot/vlev_${n}_g7/stats.json ] && continue
  echo "== $n $(date +%T)"
  caffeinate -i nice -n 15 /opt/anaconda3/bin/python3 -W ignore vlevels.py --name $n --at=$at --tag g7 --levels 200,100,50 --workers $W
done
echo "all done $(date +%T)"
