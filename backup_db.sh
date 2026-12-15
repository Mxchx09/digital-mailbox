#!/usr/bin/env bash
set -eou pipefail

BACKUP_PATH_INTERNAL='/data/backups'
CONTAINER_NAME='postfach'

ENGINE="${ENGINE:-podman}"

FILENAME="backup_$(date +%Y-%m-%d_%H-%M-%S).db"

if [[ -z "${BACKUP_PATH:-}" ]]; then
    echo "Bitte setze die BACKUP_PATH Umgebungsvariable" >&2
    exit 1
fi

# check if directory exists
if [[ ! -d "$BACKUP_PATH" ]]; then
    echo "Backup-Pfad ($BACKUP_PATH) nicht gefunden" >&2
    exit 1
fi

echo "Backup erstellen..."
"$ENGINE" exec "$CONTAINER_NAME" mkdir -p "$BACKUP_PATH_INTERNAL"
"$ENGINE" exec "$CONTAINER_NAME" flask --app src.app backup "$BACKUP_PATH_INTERNAL"/"$FILENAME"

echo "Auf host kopieren..."
"$ENGINE" cp "$CONTAINER_NAME":"$BACKUP_PATH_INTERNAL"/"$FILENAME" "$BACKUP_PATH"/
"$ENGINE" exec "$CONTAINER_NAME" rm "$BACKUP_PATH_INTERNAL/$FILENAME"

echo "Gespeichert: $BACKUP_PATH/$FILENAME"
