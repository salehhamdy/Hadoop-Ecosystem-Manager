"""Persistent UTF-8 NDJSON chronological memory store for MemoDirectory."""
import csv
import datetime
import json
import os
import threading
from dataclasses import asdict, dataclass

MEMO_TYPES: tuple[str, ...] = (
    "action",
    "command",
    "file",
    "transfer",
    "connection",
    "decision",
    "conversation",
    "task",
    "outcome",
)


def default_memo_dir() -> str:
    """Default workspace 'memo' directory for persistent NDJSON memory logs."""
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "memo")


@dataclass(frozen=True)
class MemoEntry:
    id: int
    timestamp: str  # YYYY-MM-DD HH:MM:SS
    day: str        # YYYY-MM-DD
    entry_type: str
    title: str
    detail: str
    outcome: str
    tool: str
    target: str


def _dict_to_entry(d: dict) -> MemoEntry:
    ts = str(d.get("timestamp", ""))
    return MemoEntry(
        id=int(d.get("id", 0)),
        timestamp=ts,
        day=str(d.get("day") or ts[:10]),
        entry_type=str(d.get("entry_type", "action")),
        title=str(d.get("title", "")),
        detail=str(d.get("detail", "")),
        outcome=str(d.get("outcome", "ok")),
        tool=str(d.get("tool", "")),
        target=str(d.get("target", "")),
    )


class MemoStore:
    """Thread-safe persistent chronological memory store saved as daily UTF-8 NDJSON files."""

    def __init__(self, memo_dir: str | None = None):
        self.dir_path = memo_dir or default_memo_dir()
        self.path = self.dir_path
        os.makedirs(self.dir_path, exist_ok=True)
        self._lock = threading.Lock()
        self._next_id = self._scan_max_id() + 1

    def _ndjson_files(self) -> list[str]:
        if not os.path.isdir(self.dir_path):
            return []
        files = [f for f in os.listdir(self.dir_path) if f.endswith(".ndjson")]
        files.sort(reverse=True)
        return [os.path.join(self.dir_path, f) for f in files]

    def _scan_max_id(self) -> int:
        max_id = 0
        for fp in self._ndjson_files():
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                            max_id = max(max_id, int(obj.get("id", 0)))
                        except (ValueError, TypeError):
                            pass
            except OSError:
                pass
        return max_id

    def _file_for_day(self, day: str) -> str:
        safe_day = "".join(c for c in day if c.isdigit() or c == "-") or "unknown"
        return os.path.join(self.dir_path, f"{safe_day}.ndjson")

    def record(
        self,
        entry_type: str,
        title: str,
        detail: str = "",
        outcome: str = "ok",
        tool: str = "",
        target: str = "",
        timestamp: str | None = None,
    ) -> MemoEntry:
        et = (entry_type or "action").strip().lower()
        if et not in MEMO_TYPES:
            et = "action"
        ts = (timestamp or datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")).strip()
        day = ts[:10]
        clean_title = (title or "").strip() or et.title()
        clean_detail = (detail or "").strip()
        clean_outcome = (outcome or "ok").strip().lower()
        clean_tool = (tool or "").strip()
        clean_target = (target or "").strip()

        with self._lock:
            entry = MemoEntry(
                id=self._next_id,
                timestamp=ts,
                day=day,
                entry_type=et,
                title=clean_title,
                detail=clean_detail,
                outcome=clean_outcome,
                tool=clean_tool,
                target=clean_target,
            )
            self._next_id += 1
            os.makedirs(self.dir_path, exist_ok=True)
            fp = self._file_for_day(day)
            with open(fp, "a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
                f.flush()
            return entry

    def _date_bounds(self, period: str = "All time", date_from: str = "", date_to: str = "") -> tuple[str, str]:
        p = (period or "All time").strip()
        today = datetime.date.today()
        if p == "Today":
            d = today.isoformat()
            return d, d
        if p == "Last 7 days":
            return (today - datetime.timedelta(days=6)).isoformat(), today.isoformat()
        if p == "Last 30 days":
            return (today - datetime.timedelta(days=29)).isoformat(), today.isoformat()
        return (date_from or "").strip(), (date_to or "").strip()

    def _load_entries(self, eff_from: str = "", eff_to: str = "") -> list[MemoEntry]:
        items: list[MemoEntry] = []
        for fp in self._ndjson_files():
            day_name = os.path.splitext(os.path.basename(fp))[0]
            if len(day_name) == 10 and day_name[4] == "-":
                if eff_from and day_name < eff_from:
                    continue
                if eff_to and day_name > eff_to:
                    continue
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                            if isinstance(obj, dict):
                                items.append(_dict_to_entry(obj))
                        except (ValueError, TypeError):
                            pass
            except OSError:
                pass
        items.sort(key=lambda e: (e.timestamp, e.id), reverse=True)
        return items

    def _filter_entries(
        self,
        search: str = "",
        entry_type: str = "All",
        date_from: str = "",
        date_to: str = "",
        period: str = "All time",
        outcome: str = "All",
    ) -> list[MemoEntry]:
        eff_from, eff_to = self._date_bounds(period, date_from, date_to)
        q = (search or "").strip().lower()
        et = (entry_type or "").strip().lower()
        oc = (outcome or "").strip().lower()

        with self._lock:
            all_items = self._load_entries(eff_from, eff_to)

        out: list[MemoEntry] = []
        for e in all_items:
            if et and et not in ("all", "all types") and e.entry_type != et:
                continue
            if oc and oc not in ("all", "all outcomes") and e.outcome != oc:
                continue
            if eff_from and e.day < eff_from:
                continue
            if eff_to and e.day > eff_to:
                continue
            if q and not (
                q in e.title.lower()
                or q in e.detail.lower()
                or q in e.tool.lower()
                or q in e.target.lower()
            ):
                continue
            out.append(e)
        return out

    def query(
        self,
        search: str = "",
        entry_type: str = "All",
        date_from: str = "",
        date_to: str = "",
        period: str = "All time",
        outcome: str = "All",
        limit: int = 200,
        offset: int = 0,
    ) -> list[MemoEntry]:
        matched = self._filter_entries(search, entry_type, date_from, date_to, period, outcome)
        return matched[int(offset) : int(offset) + int(limit)]

    def count(
        self,
        search: str = "",
        entry_type: str = "All",
        date_from: str = "",
        date_to: str = "",
        period: str = "All time",
        outcome: str = "All",
    ) -> int:
        return len(self._filter_entries(search, entry_type, date_from, date_to, period, outcome))

    def stats(self) -> dict[str, int]:
        today = datetime.date.today().isoformat()
        with self._lock:
            all_items = self._load_entries()
        days = {e.day for e in all_items}
        today_count = sum(1 for e in all_items if e.day == today)
        return {"total": len(all_items), "today": today_count, "days": len(days)}

    @staticmethod
    def grouped_by_day(entries: list[MemoEntry]) -> list[tuple[str, list[MemoEntry]]]:
        groups: list[tuple[str, list[MemoEntry]]] = []
        by_day: dict[str, list[MemoEntry]] = {}
        for e in entries:
            if e.day not in by_day:
                bucket: list[MemoEntry] = []
                by_day[e.day] = bucket
                groups.append((e.day, bucket))
            by_day[e.day].append(e)
        return groups

    @staticmethod
    def export(dest_path: str, entries: list[MemoEntry]) -> int:
        parent = os.path.dirname(os.path.abspath(dest_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        ext = os.path.splitext(dest_path)[1].lower()
        if ext == ".ndjson":
            with open(dest_path, "w", encoding="utf-8") as f:
                for e in entries:
                    f.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")
        elif ext == ".json":
            with open(dest_path, "w", encoding="utf-8") as f:
                json.dump([asdict(e) for e in entries], f, indent=2, ensure_ascii=False)
        elif ext == ".csv":
            with open(dest_path, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["id", "timestamp", "day", "entry_type", "title", "detail", "outcome", "tool", "target"])
                for e in entries:
                    w.writerow([e.id, e.timestamp, e.day, e.entry_type, e.title, e.detail, e.outcome, e.tool, e.target])
        else:
            with open(dest_path, "w", encoding="utf-8") as f:
                f.write("# MemoDirectory Timeline\n\n")
                for day, items in MemoStore.grouped_by_day(entries):
                    f.write(f"## {day}\n\n")
                    for e in items:
                        tm = e.timestamp[11:]
                        meta = f"[{e.entry_type.upper()}]" + (f" ({e.tool})" if e.tool else "")
                        f.write(f"- **{tm}** {meta} **{e.title}** — *{e.outcome}*\n")
                        if e.detail:
                            f.write(f"  {e.detail}\n")
                    f.write("\n")
        return len(entries)

    def close(self):
        return None
