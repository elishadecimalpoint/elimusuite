#!/usr/bin/env bash
# Nightly PostgreSQL + uploads backup for a VPS. Cron: 30 1 * * * /srv/elimusuite/deploy/backup_postgres.sh
# Copy the backup folder off the server (e.g. rclone to cloud storage) — a backup on the same disk is not a backup.
set -euo pipefail
set -a; source /srv/elimusuite/.env; set +a
DEST=${BACKUP_DIR:-/srv/backups/elimusuite}
STAMP=$(date +%Y%m%d-%H%M)
mkdir -p "$DEST"
pg_dump --format=custom --no-owner "$DATABASE_URL" > "$DEST/db-$STAMP.dump"
tar -czf "$DEST/media-$STAMP.tar.gz" -C "${MEDIA_ROOT:-/srv/elimusuite/media}" .
find "$DEST" -type f -mtime +${BACKUP_KEEP_DAYS:-30} -delete
echo "Backup written to $DEST ($STAMP)"
# Restore test (do this monthly on a separate database):
#   createdb elimusuite_restore && pg_restore --no-owner -d elimusuite_restore "$DEST/db-$STAMP.dump"
