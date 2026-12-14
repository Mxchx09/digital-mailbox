#!/usr/bin/python
import subprocess
from os import PathLike
import os
from pathlib import Path
import datetime
import time


class Backuper:
    def __init__(
        self,
        backup_path: PathLike[str | Path],
        engine: str = "podman",
        container_name: str = "postfach",
    ):
        self.backup_path: Path = Path(backup_path)
        self.engine: str = str(engine).lower()
        self.container_name: str = container_name
        self.backup_path_internal: Path = Path("/data/backups")
        self.filename: str = (
            "backup_" + datetime.date.fromtimestamp(time.time()).isoformat() + ".db"
        )

    @staticmethod
    def _print_p(p) -> None:
        for line in p.stdout:
            print(">>", line, end="")
        p.wait()

    def _mkdir_internal_path(self) -> None:
        try:
            CMD = [
                self.engine,
                "exec",
                self.container_name,
                "mkdir",
                "-p",
                self.backup_path_internal,
            ]
            p: subprocess.Popen = subprocess.Popen(
                CMD, stdout=subprocess.PIPE, text=True
            )
            self._print_p(p)
        except Exception as e:
            print(e)

    def _make_backup(self) -> None:
        try:
            CMD = [
                self.engine,
                "exec",
                self.container_name,
                "flask",
                "--app",
                "app",
                "backup",
                Path(self.backup_path_internal) / self.filename,
            ]
            p: subprocess.Popen = subprocess.Popen(
                CMD, stdout=subprocess.PIPE, text=True
            )
            self._print_p(p)
        except Exception as e:
            print(e)

    def _copy_host(self) -> None:
        try:
            CMD = [
                self.engine,
                "cp",
                f"{self.container_name}:{Path(self.backup_path_internal) / self.filename}",
                f"{self.backup_path}/",
            ]
            p: subprocess.Popen = subprocess.Popen(
                CMD, stdout=subprocess.PIPE, text=True
            )
            self._print_p(p)
        except Exception as e:
            print(e)

    def _clean_container(self) -> None:
        try:
            CMD = [
                self.engine,
                "exec",
                self.container_name,
                "rm",
                Path(self.backup_path_internal) / self.filename,
            ]
            p: subprocess.Popen = subprocess.Popen(
                CMD, stdout=subprocess.PIPE, text=True
            )
            self._print_p(p)
        except Exception as e:
            print(e)

    def run(self) -> None:
        self._mkdir_internal_path()
        self._make_backup()
        self._copy_host()
        self._clean_container()


if __name__ == "__main__":
    container_name: str = os.getenv("CONTAINER_NAME")
    if not container_name:
        container_name = "postfach"

    container_engine: str = os.getenv("ENGINE")
    if not container_engine:
        container_engine = "podman"

    backup_path: str = os.getenv("BACKUP_PATH")
    if not backup_path:
        print("Bitte setze die BACKUP_PATH Umgebungsvariable")
        os._exit(1)

    backuper = Backuper(backup_path, container_engine, container_name)
    backuper.run()
