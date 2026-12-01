"""Persistent rotating application log with txt/log, JSON, and CSV export."""
import csv
import datetime
import json
import logging
import os
from logging.handlers import RotatingFileHandler


def default_log_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".hdfs_client", "logs", "hdfs_client.log")


class AppLogger:
    def __init__(self, path: str | None = None, max_bytes: int = 5 * 1024 * 1024, backup_count: int = 3):
        self.path = path or default_log_path()
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        self.entries: list[tuple[str, str, str]] = []
        self._handler = RotatingFileHandler(self.path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8")
        self._handler.setFormatter(logging.Formatter("%(message)s"))
        self._log = logging.getLogger(f"hdfs_client.app.{id(self)}")
        self._log.setLevel(logging.INFO)
        self._log.propagate = False
        self._log.addHandler(self._handler)

    def write(self, msg: str, level: str = "info") -> tuple[str, str, str]:
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lvl = (level or "info").lower()
        self.entries.append((ts, lvl, msg))
        if self._handler:
            self._log.info(f"{ts} [{lvl.upper():<5}] {msg}")
            self._handler.flush()
        return ts, lvl, msg

    def filtered(self, level: str | None = None) -> list[tuple[str, str, str]]:
        if not level or level.lower() == "all":
            return list(self.entries)
        want = level.lower()
        return [e for e in self.entries if e[1] == want]

    def export(self, dest_path: str, level: str | None = None) -> int:
        rows = self.filtered(level)
        ext = os.path.splitext(dest_path)[1].lower()
        parent = os.path.dirname(os.path.abspath(dest_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        if ext == ".json":
            payload = [{"timestamp": ts, "level": lvl, "message": msg} for ts, lvl, msg in rows]
            with open(dest_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
        elif ext == ".csv":
            with open(dest_path, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["timestamp", "level", "message"])
                w.writerows(rows)
        else:
            with open(dest_path, "w", encoding="utf-8") as f:
                for ts, lvl, msg in rows:
                    f.write(f"{ts} [{lvl.upper():<5}] {msg}\n")
        return len(rows)

    def clear(self):
        self.entries.clear()

    def close(self):
        if self._handler:
            self._log.removeHandler(self._handler)
            self._handler.close()
            self._handler = None
