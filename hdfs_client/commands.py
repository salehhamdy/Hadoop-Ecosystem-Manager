"""Registry of all HDFS and cluster commands (single backbone for GUI forms, palette, and CLI preview)."""
import bz2
import datetime
import gzip
import io
import json
import os
import re
import shlex
import subprocess
import zipfile
from dataclasses import dataclass
from typing import Callable

import requests

from .core.errors import HdfsError, NotFound
from .core.filesystem import CHUNK, _ProgressReader

_OCTAL_RE = re.compile(r"^[0-7]{3,4}$")

CATEGORIES = (
    "Browse",
    "Transfer",
    "Organize",
    "Permissions & Storage",
    "Cluster & Admin",
)

TRANSFER_IDS = {"put", "get", "cp", "append", "getmerge", "merge", "move_from_local", "move_to_local"}


def format_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _fmt_time(ms):
    return datetime.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d %H:%M:%S")


def _q(val):
    return shlex.quote(str(val or ""))


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    kind: str  # hdfs_path | local_path | text | int | bool | perm | choice
    default: object = None
    required: bool = True
    help: str = ""
    choices: tuple = ()


@dataclass(frozen=True)
class Command:
    id: str
    label: str
    category: str
    description: str
    params: tuple[Param, ...]
    risk: str  # safe | caution | destructive
    execute: Callable
    to_cli: Callable
    mutates_parent: bool = False
    tool: str = "HDFS"
    flags_help: str = ""
    example: str = ""
    gotchas: str = ""
    container: str = ""


def format_command_reference(cmd: Command, params: dict | None = None) -> str:
    vals = {p.name: p.default for p in cmd.params}
    if params:
        vals.update(params)
    return "\n".join([
        f"Full command:       {cmd.to_cli(vals)}",
        f"What it does:       {cmd.description}",
        f"Important flags:    {cmd.flags_help or '(none)'}",
        f"Practical example:  {cmd.example or cmd.to_cli(vals)}",
        f"Variations & gotchas: {cmd.gotchas or 'Verify path and permissions before running.'}",
    ])


def validate_params(cmd: Command, params: dict) -> list[str]:
    errs = []
    for p in cmd.params:
        val = params.get(p.name, p.default)
        if p.kind == "bool":
            continue
        if p.kind == "int":
            try:
                iv = int(val)
            except (TypeError, ValueError):
                errs.append(f"{p.label}: enter a whole number.")
                continue
            min_v = 1 if p.name in ("replication", "partitions") else 0
            if iv < min_v:
                errs.append(f"{p.label}: must be at least {min_v}.")
            continue
        s = str(val or "").strip()
        if p.required and not s:
            errs.append(f"{p.label}: required.")
            continue
        if p.kind == "perm" and s and not _OCTAL_RE.match(s):
            errs.append(f"{p.label}: enter 3 or 4 octal digits (e.g. 755).")
        if p.kind == "choice" and p.choices and s not in p.choices:
            errs.append(f"{p.label}: choose one of {', '.join(p.choices)}.")
    if cmd.id == "chown":
        if not str(params.get("owner") or "").strip() and not str(params.get("group") or "").strip():
            errs.append("Owner or Group: enter at least one.")
    if cmd.id == "append":
        if not str(params.get("text") or "") and not str(params.get("local") or "").strip():
            errs.append("Text or Local file: provide text or pick a file to append.")
    if cmd.id == "balancer":
        try:
            th = int(params.get("threshold", 10))
            if not 1 <= th <= 100:
                errs.append("Threshold (%): enter a value between 1 and 100.")
        except (TypeError, ValueError):
            errs.append("Threshold (%): enter a value between 1 and 100.")
    if cmd.id == "quota":
        act = str(params.get("action") or "setSpaceQuota")
        if act in ("setQuota", "setSpaceQuota") and not str(params.get("value") or "").strip():
            errs.append("Value: required for setQuota / setSpaceQuota.")
    if cmd.id == "snapshot":
        act = str(params.get("action") or "list")
        if act in ("allow", "create", "delete") and not str(params.get("path") or "").strip():
            errs.append("HDFS folder: required.")
        if act == "delete" and not str(params.get("name") or "").strip():
            errs.append("Snapshot name: required for delete.")
    return errs


# -- helpers for cluster/admin commands --------------------------------------
def cluster_report(profile) -> str:
    try:
        r = requests.get(f"{profile.webhdfs_url}/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo", timeout=5)
        r.raise_for_status()
        beans = r.json().get("beans") or []
    except (requests.RequestException, ValueError) as e:
        raise HdfsError(f"Could not read NameNode JMX: {e}", "Check the cluster is running and port 9870 is reachable.") from e
    if not beans:
        raise HdfsError("NameNode JMX returned no NameNodeInfo bean.")
    b = beans[0]
    live = json.loads(b["LiveNodes"]) if isinstance(b.get("LiveNodes"), str) else (b.get("LiveNodes") or {})
    dead = json.loads(b["DeadNodes"]) if isinstance(b.get("DeadNodes"), str) else (b.get("DeadNodes") or {})
    safemode = b.get("Safemode") or "OFF"
    lines = [
        f"Cluster ID:        {b.get('ClusterId', 'unknown')}",
        f"Hadoop Version:    {b.get('Version', 'unknown')}",
        f"Safe Mode:         {safemode}",
        f"Total Capacity:    {format_size(b.get('Total', 0))}",
        f"DFS Used:          {format_size(b.get('Used', 0))} ({b.get('PercentUsed', 0):.2f}%)",
        f"DFS Remaining:     {format_size(b.get('Free', 0))} ({b.get('PercentRemaining', 0):.2f}%)",
        f"Non-DFS Used:      {format_size(b.get('NonDfsUsedSpace', 0))}",
        f"Total Blocks:      {b.get('TotalBlocks', 0)}",
        f"Missing Blocks:    {b.get('NumberOfMissingBlocks', 0)}",
        f"Low-Redundancy:    {b.get('HighestPriorityLowRedundancyReplicatedBlocks', 0)}",
        f"Live DataNodes:    {len(live)}",
    ]
    for node, info in sorted(live.items()):
        lines.append(
            f"  - {node} ({info.get('infoAddr', '?')}): {info.get('adminState', '?')}, "
            f"used {format_size(info.get('used', 0))} / {format_size(info.get('capacity', 0))}, "
            f"blocks {info.get('numBlocks', 0)}"
        )
    lines.append(f"Dead DataNodes:    {len(dead)}")
    for node in sorted(dead):
        lines.append(f"  - {node}")
    return "\n".join(lines)


def _docker_hdfs(profile, args) -> str:
    if not getattr(profile, "docker", False):
        raise HdfsError("This command requires a local Docker profile.", "Enable Docker checks in the connection profile.")
    try:
        r = subprocess.run(["docker", "exec", profile.namenode_container, "hdfs", *args],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HdfsError(f"Failed to run docker exec: {e}", "Make sure Docker Desktop is running.") from e
    out = "\n".join(part for part in (r.stdout.strip(), r.stderr.strip()) if part)
    if r.returncode != 0:
        raise HdfsError(f"hdfs {' '.join(args)} failed (exit {r.returncode}): {out}")
    return out or "(no output)"


# -- formatters & executors --------------------------------------------------
def _fmt_entries(entries):
    if not entries:
        return "(empty)"
    rows = []
    for st in sorted(entries, key=lambda s: (not s.is_dir, s.path.lower())):
        kind = "d" if st.is_dir else "-"
        rep = "-" if st.is_dir else str(st.replication)
        size = "-" if st.is_dir else format_size(st.length)
        rows.append(f"{kind} {st.permission:>4}  {rep:>2}  {st.owner:<10} {st.group:<10} {size:>10}  {_fmt_time(st.mtime_ms)}  {st.path}")
    return "\n".join(rows)


def _exec_ls(fs, profile, params, cb=None):
    entries = fs.ls(params["path"], recursive=bool(params.get("recursive")))
    return f"Found {len(entries)} item(s) under {params['path']}:\n" + _fmt_entries(entries)


def _exec_stat(fs, profile, params, cb=None):
    st = fs.stat(params["path"])
    return "\n".join([
        f"Path:         {st.path}",
        f"Type:         {'DIRECTORY' if st.is_dir else 'FILE'}",
        f"Size:         {st.length} bytes ({format_size(st.length)})",
        f"Owner/Group:  {st.owner}:{st.group}",
        f"Permission:   {st.permission}",
        f"Replication:  {st.replication}",
        f"Block size:   {format_size(st.block_size)} ({st.block_size} bytes)",
        f"Modified:     {_fmt_time(st.mtime_ms)}",
    ])


def _exec_du(fs, profile, params, cb=None):
    cs = fs.du(params["path"])
    return "\n".join([
        f"Path:            {params['path']}",
        f"Logical Size:    {format_size(cs.get('length', 0))} ({cs.get('length', 0)} bytes)",
        f"Space Consumed:  {format_size(cs.get('spaceConsumed', 0))} (with replication)",
        f"Files:           {cs.get('fileCount', 0)}",
        f"Directories:     {cs.get('directoryCount', 0)}",
        f"Quota:           {cs.get('quota', -1)}",
        f"Space Quota:     {cs.get('spaceQuota', -1)}",
    ])


def _decode_preview(data: bytes) -> str:
    if not data:
        return "(empty file)"
    return data.decode("utf-8", errors="replace")


def _exec_head(fs, profile, params, cb=None):
    n = int(params.get("max_bytes", 65536))
    return _decode_preview(fs.head(params["path"], max_bytes=n))


def _exec_tail(fs, profile, params, cb=None):
    n = int(params.get("max_bytes", 65536))
    return _decode_preview(fs.tail(params["path"], max_bytes=n))


def _exec_find(fs, profile, params, cb=None):
    hits = fs.find(params["path"], params.get("pattern") or "*")
    return f"Matched {len(hits)} item(s):\n" + _fmt_entries(hits)


def _exec_checksum(fs, profile, params, cb=None):
    cs = fs.checksum(params["path"])
    return "\n".join([
        f"Path:       {params['path']}",
        f"Algorithm:  {cs.get('algorithm', '?')}",
        f"Length:     {cs.get('length', '?')}",
        f"Checksum:   {cs.get('bytes', '')}",
    ])


def _exec_put(fs, profile, params, cb=None):
    rep = int(params["replication"]) if params.get("replication") else None
    fs.put(params["local"], params["remote"], overwrite=bool(params.get("overwrite")), replication=rep, progress=cb)
    return f"Uploaded {params['local']} -> {params['remote']}"


def _exec_get(fs, profile, params, cb=None):
    fs.get(params["remote"], params["local"], progress=cb)
    return f"Downloaded {params['remote']} -> {params['local']}"


def _exec_cp(fs, profile, params, cb=None):
    fs.cp(params["src"], params["dst"], overwrite=bool(params.get("overwrite")), progress=cb)
    return f"Copied {params['src']} -> {params['dst']}"


def _exec_mv(fs, profile, params, cb=None):
    fs.mv(params["src"], params["dst"])
    return f"Moved {params['src']} -> {params['dst']}"


def _exec_append(fs, profile, params, cb=None):
    local = str(params.get("local") or "").strip()
    remote = params["remote"]
    if local:
        size = os.path.getsize(local)
        if size == 0:
            if cb:
                cb(0, 0)
            return f"Appended 0 bytes from {local} to {remote}"
        with open(local, "rb") as f:
            fs.append(remote, _ProgressReader(f, size, cb))
        return f"Appended {format_size(size)} from {local} to {remote}"
    data = str(params.get("text") or "").encode("utf-8")
    fs.append(remote, data)
    return f"Appended {len(data)} bytes to {remote}"


def _exec_mkdir(fs, profile, params, cb=None):
    fs.mkdir(params["path"])
    return f"Created directory {params['path']}"


def _exec_touch(fs, profile, params, cb=None):
    fs.touch(params["path"])
    return f"Touched {params['path']}"


def _exec_rm(fs, profile, params, cb=None):
    fs.rm(params["path"], recursive=bool(params.get("recursive")))
    return f"Deleted {params['path']}"


def _exec_concat(fs, profile, params, cb=None):
    sources = [s.strip() for s in str(params["sources"]).split(",") if s.strip()]
    fs.concat(params["target"], sources)
    return f"Concatenated {len(sources)} source(s) into {params['target']}"


def _exec_truncate(fs, profile, params, cb=None):
    done = fs.truncate(params["path"], int(params["new_length"]))
    state = "completed" if done else "initiated (block recovery in progress)"
    return f"Truncate {params['path']} to {params['new_length']} bytes: {state}"


def _exec_chmod(fs, profile, params, cb=None):
    fs.chmod(params["path"], params["permission"], recursive=bool(params.get("recursive")))
    return f"Set permissions on {params['path']} to {params['permission']}"


def _exec_chown(fs, profile, params, cb=None):
    owner = str(params.get("owner") or "").strip() or None
    group = str(params.get("group") or "").strip() or None
    fs.chown(params["path"], owner=owner, group=group, recursive=bool(params.get("recursive")))
    return f"Updated ownership on {params['path']} ({owner or '-'}:{group or '-'})"


def _exec_setrep(fs, profile, params, cb=None):
    rep = int(params["replication"])
    fs.set_replication(params["path"], rep, recursive=bool(params.get("recursive")))
    return f"Set replication on {params['path']} to {rep}"


def _exec_cluster_report(fs, profile, params, cb=None):
    return cluster_report(profile)


def _exec_blocks(fs, profile, params, cb=None):
    blks = fs.blocks(params["path"])
    if not blks:
        return f"No blocks reported for {params['path']} (0-byte file)."
    lines = [f"Blocks for {params['path']} ({len(blks)} block(s)):"]
    for i, b in enumerate(blks):
        hosts = ", ".join(b.get("hosts", []))
        lines.append(
            f"  [{i}] offset={b.get('offset', 0)} len={format_size(b.get('length', 0))} "
            f"corrupt={b.get('corrupt', False)} hosts=[{hosts}]"
        )
    return "\n".join(lines)


def _exec_fsck(fs, profile, params, cb=None):
    return _docker_hdfs(profile, ["fsck", params["path"], "-files", "-blocks", "-locations"])


def _exec_safemode(fs, profile, params, cb=None):
    return _docker_hdfs(profile, ["dfsadmin", "-safemode", params["action"]])


def _exec_cat(fs, profile, params, cb=None):
    n = int(params.get("max_bytes", 262144))
    return _decode_preview(fs.head(params["path"], max_bytes=n))


def _exec_df(fs, profile, params, cb=None):
    path = params.get("path") or "/"
    try:
        r = requests.get(f"{profile.webhdfs_url}/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo", timeout=5)
        r.raise_for_status()
        beans = r.json().get("beans") or []
        if beans:
            b = beans[0]
            pct = float(b.get("PercentUsed") or 0.0)
            return "\n".join([
                f"Filesystem            Path          Size        Used      Available  Use%",
                f"{profile.webhdfs_url:<22}{path:<14}{format_size(b.get('Total', 0)):<12}"
                f"{format_size(b.get('Used', 0)):<10}{format_size(b.get('Free', 0)):<11}{pct:.1f}%",
            ])
    except (requests.RequestException, ValueError):
        if getattr(profile, "docker", False):
            return _docker_hdfs(profile, ["dfs", "-df", "-h", path])
        raise
    return _docker_hdfs(profile, ["dfs", "-df", "-h", path])


def _exec_count(fs, profile, params, cb=None):
    path = params.get("path") or "/"
    cs = fs.du(path)
    q = cs.get("quota", -1)
    sq = cs.get("spaceQuota", -1)
    fc = cs.get("fileCount", 0)
    dc = cs.get("directoryCount", 0)
    length = cs.get("length", 0)
    space = cs.get("spaceConsumed", 0)
    rem_q = "inf" if q < 0 else str(max(0, q - fc - dc))
    rem_sq = "inf" if sq < 0 else format_size(max(0, sq - space))
    return "\n".join([
        f"Path:             {path}",
        f"Quota:            {'none' if q < 0 else q} (remaining: {rem_q})",
        f"Space Quota:      {'none' if sq < 0 else format_size(sq)} (remaining: {rem_sq})",
        f"Directories:      {dc}",
        f"Files:            {fc}",
        f"Content Size:     {format_size(length)} ({length} bytes)",
    ])


def _exec_text(fs, profile, params, cb=None):
    path = params["path"]
    n = int(params.get("max_bytes", 262144))
    data = fs.head(path, max_bytes=n)
    if not data:
        return "(empty file)"
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".gz" or data[:2] == b"\x1f\x8b":
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
                return _decode_preview(gz.read(n))
        if ext == ".bz2" or data[:3] == b"BZh":
            return _decode_preview(bz2.decompress(data)[:n])
        if ext == ".zip" or data[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                first = next((i for i in zf.infolist() if not i.is_dir()), None)
                if first:
                    return f"[{first.filename}]\n" + _decode_preview(zf.read(first.filename)[:n])
    except Exception as e:
        return f"(Could not decompress {path}: {e})\n\n" + _decode_preview(data)
    return _decode_preview(data)


def _exec_test_path(fs, profile, params, cb=None):
    path = params["path"]
    flag = params.get("check") or "-e"
    try:
        st = fs.stat(path)
    except NotFound:
        return f"FALSE (exit 1): {flag} {path} — path does not exist"
    checks = {
        "-e": (True, "exists"),
        "-d": (st.is_dir, "is a directory" if st.is_dir else "is not a directory"),
        "-f": (not st.is_dir, "is a file" if not st.is_dir else "is a directory"),
        "-s": (not st.is_dir and st.length > 0, f"non-empty ({format_size(st.length)})" if not st.is_dir and st.length > 0 else "empty or directory"),
        "-z": (not st.is_dir and st.length == 0, "0 bytes" if not st.is_dir and st.length == 0 else f"{format_size(st.length)}"),
    }
    ok, msg = checks.get(flag, (True, "exists"))
    return f"{'TRUE (exit 0)' if ok else 'FALSE (exit 1)'}: {flag} {path} — {msg}"


def _exec_getmerge(fs, profile, params, cb=None):
    n, b = fs.getmerge(
        params["src"], params["local"],
        add_nl=bool(params.get("add_nl", True)),
        skip_empty=bool(params.get("skip_empty")),
        progress=cb,
    )
    return f"Merged {n} file(s) ({format_size(b)}) -> {params['local']}"


def _exec_merge(fs, profile, params, cb=None):
    rep = int(params["replication"]) if params.get("replication") else None
    n, b = fs.merge(
        params["src"], params["target"],
        add_nl=bool(params.get("add_nl", True)),
        overwrite=bool(params.get("overwrite")),
        replication=rep, progress=cb,
    )
    return f"Merged {n} file(s) ({format_size(b)}) -> {params['target']}"


def _exec_move_from_local(fs, profile, params, cb=None):
    local, remote = params["local"], params["remote"]
    if not os.path.isfile(local):
        raise HdfsError(f"Host file not found: {local}")
    fs.put(local, remote, overwrite=bool(params.get("overwrite")), progress=cb)
    os.remove(local)
    return f"Moved {local} -> {remote} (local file deleted)"


def _exec_move_to_local(fs, profile, params, cb=None):
    remote, local = params["remote"], params["local"]
    fs.get(remote, local, progress=cb)
    fs.rm(remote, recursive=False)
    return f"Moved {remote} -> {local} (HDFS file deleted)"


def _exec_rmdir(fs, profile, params, cb=None):
    fs.rmdir(params["path"])
    return f"Removed empty directory {params['path']}"


def _exec_expunge(fs, profile, params, cb=None):
    args = ["dfs", "-expunge", "-immediate"] if params.get("immediate") else ["dfs", "-expunge"]
    return _docker_hdfs(profile, args)


def _exec_getfacl(fs, profile, params, cb=None):
    path = params["path"]
    if not params.get("recursive"):
        try:
            acl = fs.t.json("GET", path, "GETACLSTATUS", retry=True).get("AclStatus", {})
            lines = [
                f"# file: {path}",
                f"# owner: {acl.get('owner', '?')}",
                f"# group: {acl.get('group', '?')}",
            ]
            for e in acl.get("entries", []):
                lines.append(e)
            return "\n".join(lines)
        except HdfsError:
            if getattr(profile, "docker", False):
                return _docker_hdfs(profile, ["dfs", "-getfacl", path])
            raise
    return _docker_hdfs(profile, ["dfs", "-getfacl", "-R", path])


def _exec_setfacl(fs, profile, params, cb=None):
    args = ["dfs", "-setfacl"]
    if params.get("recursive"):
        args.append("-R")
    mode = params.get("mode") or "-m"
    args.append(mode)
    spec = str(params.get("spec") or "").strip()
    if mode != "-b" and spec:
        args.append(spec)
    args.append(params["path"])
    return _docker_hdfs(profile, args)


def _exec_snapshot(fs, profile, params, cb=None):
    act = params.get("action") or "list"
    path = str(params.get("path") or "").strip()
    name = str(params.get("name") or "").strip()
    if act == "list":
        return _docker_hdfs(profile, ["lsSnapshottableDir"])
    if act == "allow":
        return _docker_hdfs(profile, ["dfsadmin", "-allowSnapshot", path])
    if act == "create":
        args = ["dfs", "-createSnapshot", path] + ([name] if name else [])
        return _docker_hdfs(profile, args)
    return _docker_hdfs(profile, ["dfs", "-deleteSnapshot", path, name])


def _exec_quota(fs, profile, params, cb=None):
    act = params.get("action") or "setSpaceQuota"
    path = params["path"]
    val = str(params.get("value") or "").strip()
    args = ["dfsadmin", f"-{act}"] + ([val] if act in ("setQuota", "setSpaceQuota") else []) + [path]
    return _docker_hdfs(profile, args)


def _exec_balancer(fs, profile, params, cb=None):
    return _docker_hdfs(profile, ["balancer", "-threshold", str(int(params.get("threshold") or 10))])


# -- command definitions -----------------------------------------------------
COMMANDS: list[Command] = [
    # Browse
    Command(
        id="ls", label="List directory", category="Browse",
        description="List files and subfolders at an HDFS path.",
        params=(
            Param("path", "HDFS path", "hdfs_path", default="/"),
            Param("recursive", "Include subfolders", "bool", default=False, required=False),
        ),
        risk="safe", execute=_exec_ls,
        to_cli=lambda p: f"hdfs dfs -ls {'-R ' if p.get('recursive') else ''}{_q(p.get('path') or '/')}",
        flags_help="-R: list subdirectories recursively; -h: human-readable sizes; -d: list directory entry itself.",
        example="hdfs dfs -ls -h /user/root",
        gotchas="Large directories with thousands of files can be slow with -R.",
    ),
    Command(
        id="stat", label="File / folder details", category="Browse",
        description="Show size, owner, permissions, replication, block size, and modified time.",
        params=(Param("path", "HDFS path", "hdfs_path", default="/"),),
        risk="safe", execute=_exec_stat,
        to_cli=lambda p: f"hdfs dfs -stat '%n %F size=%b rep=%r owner=%u group=%g perm=%a' {_q(p.get('path') or '/')}",
        flags_help="Format codes: %b size, %r replication, %o block size, %u owner, %g group, %a octal perm, %y mtime.",
        example="hdfs dfs -stat '%n size=%b rep=%r' /user/root/hello.txt",
        gotchas="Replication (%r) and block size (%o) are 0 for directories.",
    ),
    Command(
        id="du", label="Disk usage summary", category="Browse",
        description="Show logical size, replicated space consumed, file count, and quota.",
        params=(Param("path", "HDFS path", "hdfs_path", default="/"),),
        risk="safe", execute=_exec_du,
        to_cli=lambda p: f"hdfs dfs -du -s -h {_q(p.get('path') or '/')}",
        flags_help="-s: aggregate total for the path; -h: human-readable units; -v: show column headers.",
        example="hdfs dfs -du -s -h /user/root",
        gotchas="HDFS prints two sizes: logical size and replicated disk space (logical × replication).",
    ),
    Command(
        id="head", label="Preview first bytes", category="Browse",
        description="Preview the beginning of an HDFS file using a range read.",
        params=(
            Param("path", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("max_bytes", "Max bytes", "int", default=65536),
        ),
        risk="safe", execute=_exec_head,
        to_cli=lambda p: f"hdfs dfs -cat {_q(p.get('path'))} | head -c {int(p.get('max_bytes') or 65536)}",
        flags_help="-cat streams full file; WebHDFS range read uses offset=0&length=N; use -text for SequenceFiles.",
        example="hdfs dfs -cat /user/root/hello.txt | head -c 4096",
        gotchas="Binary formats (Parquet/ORC/Avro) appear garbled as text; use Spark or parquet-tools.",
    ),
    Command(
        id="tail", label="Tail last bytes", category="Browse",
        description="Show the last N bytes of an HDFS file.",
        params=(
            Param("path", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("max_bytes", "Max bytes", "int", default=65536),
        ),
        risk="safe", execute=_exec_tail,
        to_cli=lambda p: f"hdfs dfs -tail {_q(p.get('path'))}",
        flags_help="-f: follow appended data continuously (CLI only).",
        example="hdfs dfs -tail /user/root/app.log",
        gotchas="CLI `-tail` prints only the last 1 KB; the GUI lets you choose any byte window.",
    ),
    Command(
        id="find", label="Find files by name", category="Browse",
        description="Recursively search for files/folders matching a glob pattern (e.g. *.csv).",
        params=(
            Param("path", "Start folder", "hdfs_path", default="/"),
            Param("pattern", "Name pattern", "text", default="*"),
        ),
        risk="safe", execute=_exec_find,
        to_cli=lambda p: f"hdfs dfs -find {_q(p.get('path') or '/')} -name {_q(p.get('pattern') or '*')}",
        flags_help="-name: case-sensitive glob; -iname: case-insensitive glob; -print0: null-separated output.",
        example="hdfs dfs -find /user -name '*.csv'",
        gotchas="Quote glob patterns in shells so bash does not expand `*` against local files.",
    ),
    Command(
        id="checksum", label="File checksum", category="Browse",
        description="Compute and display HDFS checksum metadata for a file.",
        params=(Param("path", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),),
        risk="safe", execute=_exec_checksum,
        to_cli=lambda p: f"hdfs dfs -checksum {_q(p.get('path'))}",
        flags_help="-v: display block-level checksum details if supported.",
        example="hdfs dfs -checksum /user/root/hello.txt",
        gotchas="HDFS uses MD5-of-MD5-of-CRC32C, which differs from local `md5sum` or `sha256sum`.",
    ),
    # Transfer
    Command(
        id="put", label="Upload file to HDFS", category="Transfer",
        description="Stream a host file into HDFS without buffering it in memory.",
        params=(
            Param("local", "Host file", "local_path", default=""),
            Param("remote", "HDFS destination", "hdfs_path", default="/user/root/"),
            Param("overwrite", "Overwrite if exists", "bool", default=False, required=False),
            Param("replication", "Replication factor", "int", default=1),
        ),
        risk="safe", mutates_parent=True, execute=_exec_put,
        to_cli=lambda p: (
            f"hdfs dfs -D dfs.replication={int(p.get('replication') or 1)} "
            f"-put {'-f ' if p.get('overwrite') else ''}{_q(p.get('local'))} {_q(p.get('remote'))}"
        ),
        flags_help="-f: overwrite existing target; -p: preserve timestamps/permissions; -D dfs.replication=N: override replicas.",
        example="hdfs dfs -D dfs.replication=2 -put -f ./data.csv /user/root/data.csv",
        gotchas="On small Docker clusters (1-2 DataNodes), default replication=3 causes under-replicated block warnings.",
    ),
    Command(
        id="get", label="Download file to Host", category="Transfer",
        description="Stream an HDFS file down to the host machine.",
        params=(
            Param("remote", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("local", "Host destination", "local_path", default=""),
        ),
        risk="safe", execute=_exec_get,
        to_cli=lambda p: f"hdfs dfs -get {_q(p.get('remote'))} {_q(p.get('local'))}",
        flags_help="-f: overwrite local file; -p: preserve permissions; -ignoreCrc: skip CRC check on corrupt blocks.",
        example="hdfs dfs -get /user/root/hello.txt ./hello.txt",
        gotchas="Use `-getmerge` in CLI when merging partitioned Spark/MR output parts into one local file.",
    ),
    Command(
        id="cp", label="Copy within HDFS", category="Transfer",
        description="Stream-copy a file inside HDFS to a new path.",
        params=(
            Param("src", "Source HDFS path", "hdfs_path", default="/user/root/hello.txt"),
            Param("dst", "Destination HDFS path", "hdfs_path", default="/user/root/hello_copy.txt"),
            Param("overwrite", "Overwrite if exists", "bool", default=False, required=False),
        ),
        risk="safe", mutates_parent=True, execute=_exec_cp,
        to_cli=lambda p: f"hdfs dfs -cp {'-f ' if p.get('overwrite') else ''}{_q(p.get('src'))} {_q(p.get('dst'))}",
        flags_help="-f: overwrite destination; -p: preserve attributes; -d: skip creating ._COPYING_ temp file.",
        example="hdfs dfs -cp -f /user/root/a.txt /user/root/backup/a.txt",
        gotchas="For multi-TB cross-cluster copies, use `hadoop distcp` instead of `hdfs dfs -cp`.",
    ),
    Command(
        id="mv", label="Move / rename", category="Transfer",
        description="Move or rename an HDFS file or directory.",
        params=(
            Param("src", "Source HDFS path", "hdfs_path", default=""),
            Param("dst", "Destination HDFS path", "hdfs_path", default=""),
        ),
        risk="caution", mutates_parent=True, execute=_exec_mv,
        to_cli=lambda p: f"hdfs dfs -mv {_q(p.get('src'))} {_q(p.get('dst'))}",
        flags_help="No flags needed; metadata-only rename on the NameNode.",
        example="hdfs dfs -mv /user/root/old.txt /user/root/new.txt",
        gotchas="Fails if destination already exists or crosses different HDFS namespaces.",
    ),
    Command(
        id="append", label="Append to file", category="Transfer",
        description="Append text or a host file to the end of an existing HDFS file.",
        params=(
            Param("remote", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("text", "Text to append", "text", default="", required=False),
            Param("local", "Or host file (optional)", "local_path", default="", required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_append,
        to_cli=lambda p: f"hdfs dfs -appendToFile {_q(p.get('local') or '-')} {_q(p.get('remote'))}",
        flags_help="Source `-` reads from stdin; multiple local files can be listed before the HDFS destination.",
        example="echo 'new line' | hdfs dfs -appendToFile - /user/root/hello.txt",
        gotchas="Never auto-retry append on timeout; target file must already exist.",
    ),
    # Organize
    Command(
        id="mkdir", label="Create folder", category="Organize",
        description="Create an HDFS directory and any missing parent directories.",
        params=(Param("path", "New HDFS folder", "hdfs_path", default="/user/root/new_folder"),),
        risk="safe", mutates_parent=True, execute=_exec_mkdir,
        to_cli=lambda p: f"hdfs dfs -mkdir -p {_q(p.get('path'))}",
        flags_help="-p: create parent directories as needed without error if directory already exists.",
        example="hdfs dfs -mkdir -p /user/root/raw/2026",
        gotchas="Without `-p`, mkdir fails if any parent segment does not exist.",
    ),
    Command(
        id="touch", label="Touch / create empty file", category="Organize",
        description="Create a 0-byte file if missing, or update timestamps if it exists.",
        params=(Param("path", "HDFS file", "hdfs_path", default="/user/root/empty.txt"),),
        risk="safe", mutates_parent=True, execute=_exec_touch,
        to_cli=lambda p: f"hdfs dfs -touchz {_q(p.get('path'))}",
        flags_help="-touchz creates 0-byte file (fails if non-empty in some versions); Hadoop 3 `-touch` updates mtime.",
        example="hdfs dfs -touchz /user/root/_SUCCESS",
        gotchas="Great for Airflow/Oozie `_SUCCESS` marker files.",
    ),
    Command(
        id="rm", label="Delete file or folder", category="Organize",
        description="Permanently delete a file or directory (bypasses HDFS trash).",
        params=(
            Param("path", "HDFS path", "hdfs_path", default=""),
            Param("recursive", "Include subfolders (required for non-empty folders)", "bool", default=False, required=False),
        ),
        risk="destructive", mutates_parent=True, execute=_exec_rm,
        to_cli=lambda p: f"hdfs dfs -rm {'-r ' if p.get('recursive') else ''}-skipTrash {_q(p.get('path'))}",
        flags_help="-r/-R: delete directories recursively; -skipTrash: bypass trash; -f: ignore missing paths.",
        example="hdfs dfs -rm -r -skipTrash /tmp/staging",
        gotchas="WebHDFS DELETE always bypasses HDFS Trash — deleted data cannot be restored.",
    ),
    Command(
        id="concat", label="Concatenate files", category="Organize",
        description="Merge comma-separated source files into target (sources are removed).",
        params=(
            Param("target", "Target HDFS file", "hdfs_path", default=""),
            Param("sources", "Source paths (comma-separated)", "text", default=""),
        ),
        risk="caution", mutates_parent=True, execute=_exec_concat,
        to_cli=lambda p: f"hdfs dfs -concat {_q(p.get('target'))} {' '.join(_q(s.strip()) for s in str(p.get('sources') or '').split(',') if s.strip())}",
        flags_help="Target must exist; source files are moved/linked into target metadata.",
        example="hdfs dfs -concat /data/merged.bin /data/part1.bin /data/part2.bin",
        gotchas="Sources are deleted after concat and must share block size/full blocks in strict HDFS configs.",
    ),
    Command(
        id="truncate", label="Truncate file", category="Organize",
        description="Shrink an HDFS file to a specific byte length.",
        params=(
            Param("path", "HDFS file", "hdfs_path", default=""),
            Param("new_length", "New length (bytes)", "int", default=0),
        ),
        risk="destructive", mutates_parent=True, execute=_exec_truncate,
        to_cli=lambda p: f"hdfs dfs -truncate {int(p.get('new_length') or 0)} {_q(p.get('path'))}",
        flags_help="-w: wait until block recovery finishes before returning.",
        example="hdfs dfs -truncate -w 1024 /user/root/log.txt",
        gotchas="Cannot grow a file (new length must be <= current size); block recovery may run asynchronously.",
    ),
    # Permissions & Storage
    Command(
        id="chmod", label="Change permissions", category="Permissions & Storage",
        description="Set UNIX-style octal permissions using the 3x3 grid or octal code.",
        params=(
            Param("path", "HDFS path", "hdfs_path", default=""),
            Param("permission", "Permissions", "perm", default="755"),
            Param("recursive", "Apply to subfolders and files", "bool", default=False, required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_chmod,
        to_cli=lambda p: f"hdfs dfs -chmod {'-R ' if p.get('recursive') else ''}{p.get('permission') or '755'} {_q(p.get('path'))}",
        flags_help="-R: apply recursively; octal modes e.g. 755 (dirs), 644 (files), 1777 (sticky /tmp).",
        example="hdfs dfs -chmod -R 755 /user/root/shared",
        gotchas="Only effective when `dfs.permissions.enabled=true` (it is false in this local lab).",
    ),
    Command(
        id="chown", label="Change owner / group", category="Permissions & Storage",
        description="Update file or folder owner and/or group.",
        params=(
            Param("path", "HDFS path", "hdfs_path", default=""),
            Param("owner", "Owner", "text", default="", required=False),
            Param("group", "Group", "text", default="", required=False),
            Param("recursive", "Apply to subfolders and files", "bool", default=False, required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_chown,
        to_cli=lambda p: (
            f"hdfs dfs -chown {'-R ' if p.get('recursive') else ''}"
            f"{p.get('owner') or ''}{':' + p['group'] if p.get('group') else ''} {_q(p.get('path'))}"
        ),
        flags_help="-R: apply recursively; syntax `[OWNER][:[GROUP]]`.",
        example="hdfs dfs -chown -R spark:supergroup /user/spark",
        gotchas="Requires HDFS superuser privileges when permissions are enforced.",
    ),
    Command(
        id="setrep", label="Set replication factor", category="Permissions & Storage",
        description="Change block replication count for a file (or all files in a folder).",
        params=(
            Param("path", "HDFS path", "hdfs_path", default=""),
            Param("replication", "Replication factor", "int", default=1),
            Param("recursive", "Apply to files inside folder", "bool", default=False, required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_setrep,
        to_cli=lambda p: f"hdfs dfs -setrep {'-R ' if p.get('recursive') else ''}{int(p.get('replication') or 1)} {_q(p.get('path'))}",
        flags_help="-R: recurse into folders; -w: wait until blocks finish replicating.",
        example="hdfs dfs -setrep -w 2 /user/root/hello.txt",
        gotchas="Cannot exceed the number of live DataNodes if you want all replicas placed immediately.",
    ),
    # Cluster & Admin
    Command(
        id="cluster_report", label="Cluster health report", category="Cluster & Admin",
        description="Read NameNode JMX for capacity, safe mode, missing blocks, and DataNodes.",
        params=(),
        risk="safe", execute=_exec_cluster_report,
        to_cli=lambda p: "hdfs dfsadmin -report",
        flags_help="-live / -dead / -decommissioning filter DataNodes in CLI.",
        example="hdfs dfsadmin -report -live",
        gotchas="Requires NameNode admin rights on CLI; JMX endpoint works over HTTP without docker exec.",
    ),
    Command(
        id="blocks", label="Block locations", category="Cluster & Admin",
        description="Inspect block offsets, sizes, and DataNode hosts for a file (WebHDFS).",
        params=(Param("path", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),),
        risk="safe", execute=_exec_blocks,
        to_cli=lambda p: f"hdfs fsck {_q(p.get('path'))} -files -blocks -locations",
        flags_help="-files -blocks -locations: show every block ID, size, and DataNode replica host.",
        example="hdfs fsck /user/root/hello.txt -files -blocks -locations",
        gotchas="HttpFS returns HTTP 400 on GETFILEBLOCKLOCATIONS — switch profile transport to `webhdfs`.",
    ),
    Command(
        id="fsck", label="Filesystem check (fsck)", category="Cluster & Admin",
        description="Run `hdfs fsck` inside the Docker NameNode container.",
        params=(Param("path", "HDFS path", "hdfs_path", default="/"),),
        risk="safe", execute=_exec_fsck,
        to_cli=lambda p: f"hdfs fsck {_q(p.get('path') or '/')} -files -blocks -locations",
        flags_help="-delete: remove corrupt files; -move: move to /lost+found; -openforwrite: inspect open files.",
        example="hdfs fsck / -files -blocks -locations",
        gotchas="Never run `-delete` casually; inspect HEALTHY/CORRUPT report first.",
    ),
    Command(
        id="safemode", label="Safe mode control", category="Cluster & Admin",
        description="Check, enter, or leave NameNode safe mode via the Docker NameNode container.",
        params=(Param("action", "Action", "choice", default="get", choices=("get", "leave", "enter")),),
        risk="caution", execute=_exec_safemode,
        to_cli=lambda p: f"hdfs dfsadmin -safemode {p.get('action') or 'get'}",
        flags_help="get: check status; leave: force exit (careful); enter: make HDFS read-only; wait: block until off.",
        example="hdfs dfsadmin -safemode get",
        gotchas="NameNode enters safe mode on startup until DataNodes report blocks; writes fail until it leaves.",
    ),
    # Missing HDFS CLI commands (Browse / Transfer / Organize / ACL / Admin)
    Command(
        id="getmerge", label="Merge HDFS files to Host", category="Transfer",
        description="Download and concatenate an HDFS folder (or comma-separated files) into one Host file.",
        params=(
            Param("src", "HDFS folder or files", "hdfs_path", default="/user/root/"),
            Param("local", "Host destination file", "local_path", default=""),
            Param("add_nl", "Add newline between files (-nl)", "bool", default=True, required=False),
            Param("skip_empty", "Skip empty files", "bool", default=False, required=False),
        ),
        risk="safe", execute=_exec_getmerge,
        to_cli=lambda p: (
            f"hdfs dfs -getmerge {'-nl ' if p.get('add_nl', True) else ''}"
            f"{'-skip-empty-file ' if p.get('skip_empty') else ''}{_q(p.get('src'))} {_q(p.get('local'))}"
        ),
        flags_help="-nl: add newline at end of each file; -skip-empty-file: ignore 0-byte part files.",
        example="hdfs dfs -getmerge -nl /user/spark/output ./merged_output.csv",
        gotchas="Skips `_SUCCESS` and dot-files when merging a Spark/MapReduce output directory.",
    ),
    Command(
        id="merge", label="Merge HDFS files in HDFS", category="Organize",
        description="Stream-merge an HDFS folder (or comma-separated files) into one target HDFS file without keeping sources deleted.",
        params=(
            Param("src", "Source folder or files", "hdfs_path", default="/user/root/"),
            Param("target", "Target HDFS file", "hdfs_path", default="/user/root/merged.txt"),
            Param("add_nl", "Add newline between files", "bool", default=True, required=False),
            Param("overwrite", "Overwrite if target exists", "bool", default=False, required=False),
            Param("replication", "Replication factor", "int", default=1),
        ),
        risk="safe", mutates_parent=True, execute=_exec_merge,
        to_cli=lambda p: f"hdfs dfs -cat {_q(p.get('src'))} | hdfs dfs -put {'-f ' if p.get('overwrite') else ''}- {_q(p.get('target'))}",
        flags_help="Non-destructive alternative to `-concat` that works cleanly over WebHDFS/HttpFS.",
        example="hdfs dfs -cat /user/spark/parts/* | hdfs dfs -put -f - /user/spark/all.csv",
        gotchas="Unlike `-concat`, source part files stay intact and do not require full-block alignment.",
    ),
    Command(
        id="cat", label="Read file text (cat)", category="Browse",
        description="Read up to N bytes from an HDFS text file directly (bounded for safety).",
        params=(
            Param("path", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("max_bytes", "Max bytes", "int", default=262144),
        ),
        risk="safe", execute=_exec_cat,
        to_cli=lambda p: f"hdfs dfs -cat {_q(p.get('path'))}",
        flags_help="-ignoreCrc: bypass checksum validation on corrupt blocks.",
        example="hdfs dfs -cat /user/root/hello.txt",
        gotchas="GUI caps output to `max_bytes` so multi-GB files never freeze the desktop client.",
    ),
    Command(
        id="df", label="Filesystem free space (df)", category="Browse",
        description="Show NameNode filesystem capacity, used space, free space, and percentage used.",
        params=(Param("path", "HDFS path", "hdfs_path", default="/"),),
        risk="safe", execute=_exec_df,
        to_cli=lambda p: f"hdfs dfs -df -h {_q(p.get('path') or '/')}",
        flags_help="-h: human-readable units (KB, MB, GB, TB).",
        example="hdfs dfs -df -h /",
        gotchas="Reports cluster-wide HDFS capacity regardless of the path specified.",
    ),
    Command(
        id="count", label="Count files, dirs & quotas", category="Browse",
        description="Show directory count, file count, byte size, and name/space quotas.",
        params=(Param("path", "HDFS path", "hdfs_path", default="/"),),
        risk="safe", execute=_exec_count,
        to_cli=lambda p: f"hdfs dfs -count -q -h {_q(p.get('path') or '/')}",
        flags_help="-q: include quota columns; -h: human-readable sizes; -v: print header row; -e: erasure policy.",
        example="hdfs dfs -count -q -h /user/root",
        gotchas="Quota `-1` / `none` means unlimited.",
    ),
    Command(
        id="text", label="Read compressed / text file", category="Browse",
        description="Decode UTF-8 text or decompress `.gz` / `.bz2` / `.zip` HDFS files on the fly.",
        params=(
            Param("path", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("max_bytes", "Max bytes", "int", default=262144),
        ),
        risk="safe", execute=_exec_text,
        to_cli=lambda p: f"hdfs dfs -text {_q(p.get('path'))}",
        flags_help="Automatically handles gzip, bzip2, zip, and plain UTF-8 streams.",
        example="hdfs dfs -text /logs/events.json.gz",
        gotchas="SequenceFiles or Parquet/Avro formats are not decompressed by plain gzip/bzip2; use Spark/Parquet preview.",
    ),
    Command(
        id="test_path", label="Test path check (-e/-d/-f/-s/-z)", category="Browse",
        description="Test whether an HDFS path exists, is a directory/file, or is empty.",
        params=(
            Param("path", "HDFS path", "hdfs_path", default="/user/root/hello.txt"),
            Param("check", "Test flag", "choice", default="-e", choices=("-e", "-d", "-f", "-s", "-z")),
        ),
        risk="safe", execute=_exec_test_path,
        to_cli=lambda p: f"hdfs dfs -test {p.get('check') or '-e'} {_q(p.get('path'))}",
        flags_help="-e: exists; -d: directory; -f: file; -s: size > 0; -z: size == 0.",
        example="hdfs dfs -test -e /user/root/_SUCCESS && echo ready",
        gotchas="In shell scripts `hdfs dfs -test` prints nothing and sets exit code 0 (true) or 1 (false).",
    ),
    Command(
        id="move_from_local", label="Move Host file to HDFS", category="Transfer",
        description="Upload a Host file to HDFS and delete the Host copy only after upload succeeds.",
        params=(
            Param("local", "Host file", "local_path", default=""),
            Param("remote", "HDFS destination", "hdfs_path", default="/user/root/"),
            Param("overwrite", "Overwrite if exists", "bool", default=False, required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_move_from_local,
        to_cli=lambda p: f"hdfs dfs -moveFromLocal {'-f ' if p.get('overwrite') else ''}{_q(p.get('local'))} {_q(p.get('remote'))}",
        flags_help="-f: overwrite HDFS destination if it already exists.",
        example="hdfs dfs -moveFromLocal ./staging.csv /user/root/staging.csv",
        gotchas="Deletes the local file after upload succeeds; prefer `-put` unless moving staging files.",
    ),
    Command(
        id="move_to_local", label="Move HDFS file to Host", category="Transfer",
        description="Download an HDFS file to Host and delete the HDFS copy only after download succeeds.",
        params=(
            Param("remote", "HDFS file", "hdfs_path", default="/user/root/hello.txt"),
            Param("local", "Host destination", "local_path", default=""),
        ),
        risk="caution", mutates_parent=True, execute=_exec_move_to_local,
        to_cli=lambda p: f"hdfs dfs -moveToLocal {_q(p.get('remote'))} {_q(p.get('local'))}",
        flags_help="Downloads first and removes the HDFS source only after transfer finishes.",
        example="hdfs dfs -moveToLocal /tmp/export.csv ./export.csv",
        gotchas="Removal on HDFS bypasses HDFS Trash once downloaded.",
    ),
    Command(
        id="rmdir", label="Remove empty folder", category="Organize",
        description="Delete an HDFS directory only if it is completely empty (safe alternative to rm -r).",
        params=(Param("path", "Empty HDFS folder", "hdfs_path", default="/user/root/empty_dir"),),
        risk="caution", mutates_parent=True, execute=_exec_rmdir,
        to_cli=lambda p: f"hdfs dfs -rmdir {_q(p.get('path'))}",
        flags_help="--ignore-fail-on-non-empty: suppress error if folder still has entries (CLI only).",
        example="hdfs dfs -rmdir /tmp/empty_dir",
        gotchas="Fails immediately if any file or subfolder exists inside the target folder.",
    ),
    Command(
        id="expunge", label="Empty HDFS Trash (-expunge)", category="Organize",
        description="Flush HDFS Trash checkpoints inside NameNode (Docker).",
        params=(Param("immediate", "Immediate deletion (-immediate)", "bool", default=False, required=False),),
        risk="caution", execute=_exec_expunge,
        to_cli=lambda p: f"hdfs dfs -expunge {'-immediate' if p.get('immediate') else ''}".strip(),
        flags_help="-immediate: permanently purge all Trash immediately rather than waiting for retention interval.",
        example="hdfs dfs -expunge -immediate",
        gotchas="Runs inside Docker NameNode (`fs.trash.interval` is 0 by default on vanilla lab clusters).",
    ),
    Command(
        id="getfacl", label="Show HDFS ACLs (getfacl)", category="Permissions & Storage",
        description="Display POSIX/HDFS Access Control Lists for a file or folder.",
        params=(
            Param("path", "HDFS path", "hdfs_path", default="/user/root"),
            Param("recursive", "Recursive (-R)", "bool", default=False, required=False),
        ),
        risk="safe", execute=_exec_getfacl,
        to_cli=lambda p: f"hdfs dfs -getfacl {'-R ' if p.get('recursive') else ''}{_q(p.get('path'))}",
        flags_help="-R: list ACLs recursively for all descendants.",
        example="hdfs dfs -getfacl -R /user/root",
        gotchas="Requires `dfs.namenode.acls.enabled=true` on the cluster if extended ACL entries are used.",
    ),
    Command(
        id="setfacl", label="Modify HDFS ACLs (setfacl)", category="Permissions & Storage",
        description="Set, remove, or strip extended ACLs on an HDFS path via Docker.",
        params=(
            Param("path", "HDFS path", "hdfs_path", default="/user/root"),
            Param("mode", "Operation", "choice", default="-m", choices=("-m", "-x", "-b")),
            Param("spec", "ACL spec", "text", default="user::rwx,group::r-x,other::r-x", required=False),
            Param("recursive", "Recursive (-R)", "bool", default=False, required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_setfacl,
        to_cli=lambda p: (
            f"hdfs dfs -setfacl {'-R ' if p.get('recursive') else ''}{p.get('mode') or '-m'} "
            + ("" if p.get("mode") == "-b" else f"{_q(p.get('spec'))} ")
            + _q(p.get("path"))
        ),
        flags_help="-m: modify ACL; -x: remove entries; -b: remove all extended ACLs; -R: recursive.",
        example="hdfs dfs -setfacl -m user:spark:rwx /user/root/shared",
        gotchas="Requires `dfs.namenode.acls.enabled=true` in `hdfs-site.xml`.",
    ),
    Command(
        id="snapshot", label="Manage HDFS snapshots", category="Cluster & Admin",
        description="List snapshottable directories or allow/create/delete snapshots via Docker.",
        params=(
            Param("action", "Action", "choice", default="list", choices=("list", "allow", "create", "delete")),
            Param("path", "HDFS folder", "hdfs_path", default="/user/root", required=False),
            Param("name", "Snapshot name", "text", default="", required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_snapshot,
        to_cli=lambda p: (
            "hdfs lsSnapshottableDir" if (p.get("action") or "list") == "list"
            else f"hdfs dfsadmin -allowSnapshot {_q(p.get('path'))}" if p.get("action") == "allow"
            else f"hdfs dfs -createSnapshot {_q(p.get('path'))} {_q(p.get('name'))}".strip() if p.get("action") == "create"
            else f"hdfs dfs -deleteSnapshot {_q(p.get('path'))} {_q(p.get('name'))}"
        ),
        flags_help="list: `lsSnapshottableDir`; allow: enable `.snapshot` on folder; create/delete: manage point-in-time snapshots.",
        example="hdfs dfs -createSnapshot /user/root snap_20261130",
        gotchas="Folders must have `allowSnapshot` enabled before creating snapshots; `rm` fails while snapshots exist.",
    ),
    Command(
        id="quota", label="Manage directory & space quotas", category="Cluster & Admin",
        description="Set or clear file-count (`setQuota`) and byte-space (`setSpaceQuota`) quotas via Docker.",
        params=(
            Param("action", "Action", "choice", default="setSpaceQuota", choices=("setQuota", "setSpaceQuota", "clrQuota", "clrSpaceQuota")),
            Param("path", "HDFS folder", "hdfs_path", default="/user/root"),
            Param("value", "Quota value (e.g. 100 or 1g)", "text", default="1g", required=False),
        ),
        risk="caution", mutates_parent=True, execute=_exec_quota,
        to_cli=lambda p: (
            f"hdfs dfsadmin -{p.get('action') or 'setSpaceQuota'} "
            + (f"{_q(p.get('value'))} " if (p.get("action") or "setSpaceQuota") in ("setQuota", "setSpaceQuota") else "")
            + _q(p.get("path"))
        ),
        flags_help="setQuota N: max files+dirs; setSpaceQuota SIZE: max replicated bytes (supports k/m/g/t suffix).",
        example="hdfs dfsadmin -setSpaceQuota 2g /user/root",
        gotchas="Space quota counts replicated storage (`size × replication`), not logical file size.",
    ),
    Command(
        id="balancer", label="Rebalance DataNode blocks", category="Cluster & Admin",
        description="Run `hdfs balancer` inside NameNode container to level disk usage across DataNodes.",
        params=(Param("threshold", "Threshold (%)", "int", default=10),),
        risk="caution", execute=_exec_balancer,
        to_cli=lambda p: f"hdfs balancer -threshold {int(p.get('threshold') or 10)}",
        flags_help="-threshold N: max allowed percentage deviation between DataNodes and cluster average (1–100).",
        example="hdfs balancer -threshold 10",
        gotchas="Safe to run anytime; exits immediately when DataNodes are already within threshold.",
    ),
]

BY_ID: dict[str, Command] = {c.id: c for c in COMMANDS}
