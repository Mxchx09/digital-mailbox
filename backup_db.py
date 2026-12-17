#!/usr/bin/env python3
"""
Umgebungsvariablen: BACKUP_PATH (Pflicht), ENGINE (Standard: podman), CONTAINER_NAME (Standard: postfach).
"""
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

BACKUP_PATH_INTERNAL = "/data/backups"
FILENAME_FORMAT = "backup_%Y-%m-%d_%H-%M-%S.db"
KEEP_DAYS = 30


def backup(backup_path: Path, engine: str = "podman", container: str = "postfach") -> Path:
    """Backup im Container anlegen, auf den Host kopieren und im Container loeschen."""
    filename = datetime.now().strftime(FILENAME_FORMAT)
    internal = f"{BACKUP_PATH_INTERNAL}/{filename}"
    target = backup_path / filename

    def run(*args: str) -> None:
        subprocess.run([engine, *args], check=True)

    print("Backup erstellen...")
    run("exec", container, "mkdir", "-p", BACKUP_PATH_INTERNAL)
    try:
        run("exec", container, "flask", "--app", "src.app", "backup", internal)
        print("Auf Host kopieren...")
        run("cp", f"{container}:{internal}", str(target))
    finally:
        # Cleanup
        run("exec", container, "rm", "-f", internal)
    return target


def delete_old(backup_path: Path, days: int = KEEP_DAYS) -> list[Path]:
    """Backups loeschen, die aelter als `days` Tage sind (Alter laut Dateiname)."""
    cutoff = datetime.now() - timedelta(days=days)
    deleted = []
    for f in sorted(backup_path.glob("backup_*.db")):
        try:
            created = datetime.strptime(f.name, FILENAME_FORMAT)
        except ValueError:
            continue
        if created < cutoff:
            f.unlink()
            deleted.append(f)
    return deleted


def main() -> int:
    backup_path = os.getenv("BACKUP_PATH")
    if not backup_path:
        print("Bitte setze die BACKUP_PATH Umgebungsvariable", file=sys.stderr)
        return 1
    if not Path(backup_path).is_dir():
        print(f"Backup-Pfad ({backup_path}) nicht gefunden", file=sys.stderr)
        return 1
    engine = os.getenv("ENGINE") or "podman"
    container = os.getenv("CONTAINER_NAME") or "postfach"

    try:
        target = backup(Path(backup_path), engine, container)
    except FileNotFoundError:
        print(f"'{engine}' nicht gefunden", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as e:
        print(f"Fehlgeschlagen: {' '.join(e.cmd)}", file=sys.stderr)
        return 1
    print(f"Gespeichert: {target}")

    try:
        for f in delete_old(Path(backup_path)):
            print(f"Geloescht: {f}")
    except OSError as e:
        print(f"Alte Backups loeschen fehlgeschlagen: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

