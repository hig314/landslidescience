#!/bin/sh
# Push the Sentinel-1 video tiles (tiles.py) to Cloudflare R2.
#
#   tools/glaciers/s1_build/r2_tiles.sh            # OUT -> r2:<bucket>/glaciers/s1_tiles/
#   tools/glaciers/s1_build/r2_tiles.sh --dry-run
#
# Same bucket and credentials as the lidar archive (~/.r2.env, see
# tools/lidar/r2_sync.sh); public reads through lidar.landslidescience.org,
# whose CORS allows https://landslidescience.org only (dev passes the bytes
# through Django, glaciers/videos.py). The tiles go first and the manifest
# last, so a manifest never names a tile that is not there yet. `copy` never
# deletes on the remote: a tile dropped from the manifest stays as an orphan.
# A tile that changes keeps its address; the manifest's per-tile `v` is what
# gets a browser and the CDN past their cached copy.
set -eu
SRC="${S1_TILES_OUT:-/Volumes/Nunatak/glacier_s1_tiles/out}"
set -a; . "$HOME/.r2.env"; set +a
export RCLONE_CONFIG_R2_TYPE=s3 \
       RCLONE_CONFIG_R2_PROVIDER=Cloudflare \
       RCLONE_CONFIG_R2_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID" \
       RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY" \
       RCLONE_CONFIG_R2_ENDPOINT="$R2_ENDPOINT" \
       RCLONE_CONFIG_R2_NO_CHECK_BUCKET=true
DEST="R2:$R2_BUCKET/${S1_TILES_DEST:-glaciers/s1_tiles}"
/opt/homebrew/bin/rclone copy "$SRC" "$DEST" --filter '+ /a/**.mp4' --filter '+ /d/**.mp4' --filter '- *' \
    --transfers 16 --checkers 16 --s3-no-check-bucket --stats 30s --stats-one-line "$@"
/opt/homebrew/bin/rclone copy "$SRC" "$DEST" --filter '+ /manifest.json' --filter '- *' --s3-no-check-bucket "$@"
echo "pushed to $DEST"
