#!/bin/zsh
# Push the archives the global-layer rows read to the lidar bucket's overlays/
# prefix (2027-01-02). Same credentials as tools/permafrost/r2_sync_overlays.sh,
# but by name: data/overlays also holds archives no row draws any more.
# The three lf_* replace the misplaced ones in place (block_dem fix, 2026-12-29).
# copy never deletes; rerun to resume.   zsh r2_push.sh [--dry-run]
set -eu
ROOT=${0:A:h:h:h:h}
NUN=/Volumes/Nunatak/terrain_build/pmtiles
LOG=$ROOT/logs/r2_push_global.log
set -a; . $HOME/.r2.env; set +a
export RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare \
       RCLONE_CONFIG_R2_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID" RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY" \
       RCLONE_CONFIG_R2_ENDPOINT="$R2_ENDPOINT" RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true
OPTS=(--s3-chunk-size 64M --s3-upload-concurrency 4 --transfers 2 --stats 5m --stats-one-line --log-file $LOG --log-level INFO)
echo "start $(date)" >> $LOG
# small ones first, so a stop part-way leaves the cheap rows complete
print -l pfg_maat.pmtiles pfg_pzi.pmtiles clg_gpex_t10.pmtiles clg_gpex_t500.pmtiles clg_gpex_t500g.pmtiles clg_pxr_t10.pmtiles clg_pxr_t500.pmtiles \
         sd20_demand.pmtiles sd20_size.pmtiles lf_ridge_n500.pmtiles lf_ridge_r500.pmtiles lf_valley_f.pmtiles > $ROOT/logs/r2_push_a.txt
print -l sdg_contact.pmtiles pfg_pzi_fine.pmtiles pfg_maat_fine.pmtiles sdg_demand.pmtiles sdg_slope.pmtiles sdg_size.pmtiles sdg_kappa.pmtiles > $ROOT/logs/r2_push_b.txt
rclone copy $ROOT/data/overlays "r2:$R2_BUCKET/overlays/" --files-from $ROOT/logs/r2_push_a.txt $OPTS "$@"
rclone copy $NUN "r2:$R2_BUCKET/overlays/" --files-from $ROOT/logs/r2_push_b.txt $OPTS "$@"
echo "ALL DONE $(date)" >> $LOG
