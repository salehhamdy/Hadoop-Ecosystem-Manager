"""High-level FileSystem API over a transport."""
import fnmatch
import posixpath
import re
import time
from dataclasses import dataclass

from .errors import AlreadyExists, HdfsError, NotFound

CHUNK = 1024 * 1024
_OCTAL_RE = re.compile(r"^[0-7]{3,4}$")


@dataclass
class FileStatus:
    path: str
    name: str
    is_dir: bool
    length: int
    owner: str
    group: str
    permission: str
    replication: int
    block_size: int
    mtime_ms: int

    @classmethod
    def from_json(cls, parent, d):
        name = d.get("pathSuffix", "")
        return cls(posixpath.join(parent, name) if name else parent, name or posixpath.basename(parent),
                   d["type"] == "DIRECTORY", d["length"], d["owner"], d["group"], d["permission"],
                   d["replication"], d["blockSize"], d["modificationTime"])


class _ProgressReader:
    """File wrapper with a known length (so requests sets Content-Length instead of chunking)."""

    def __init__(self, f, size, cb):
        self.f, self.size, self.cb, self.done = f, size, cb, 0

    def __len__(self):
        return self.size

    def read(self, n=-1):
        b = self.f.read(CHUNK if n is None or n < 0 else n)
        self.done += len(b)
        if self.cb:
            self.cb(self.done, self.size)  # may raise to cancel
        return b


class _IterReader:
    """Adapter exposing a byte iterator as a sized file-like stream for `requests`."""

    def __init__(self, it, size, cb=None):
        self._it, self.size, self.cb, self._buf, self.done = iter(it), size, cb, b"", 0

    def __len__(self):
        return self.size

    def read(self, n=-1):
        want = CHUNK if n is None or n < 0 else n
        while len(self._buf) < want:
            try:
                self._buf += next(self._it)
            except StopIteration:
                break
        out, self._buf = self._buf[:want], self._buf[want:]
        if out and self.cb:
            self.done += len(out)
            self.cb(self.done, self.size)
        return out


class FileSystem:
    def __init__(self, transport):
        self.t = transport

    def _walk(self, path):
        for entry in self.ls(path):
            yield entry
            if entry.is_dir:
                yield from self._walk(entry.path)

    def ls(self, path="/", recursive=False):
        if recursive:
            return list(self._walk(path))
        d = self.t.json("GET", path, "LISTSTATUS", retry=True)
        return [FileStatus.from_json(path, s) for s in d["FileStatuses"]["FileStatus"]]

    def stat(self, path):
        return FileStatus.from_json(path, self.t.json("GET", path, "GETFILESTATUS", retry=True)["FileStatus"])

    def du(self, path="/"):
        return self.t.json("GET", path, "GETCONTENTSUMMARY", retry=True)["ContentSummary"]

    def exists(self, path):
        try:
            self.stat(path)
            return True
        except NotFound:
            return False

    def mkdir(self, path):
        self._ok(self.t.json("PUT", path, "MKDIRS", retry=True), f"Could not create {path}")

    def rm(self, path, recursive=False):
        self._ok(self.t.json("DELETE", path, "DELETE", recursive=str(recursive).lower()), f"Could not delete {path}")

    def mv(self, src, dst):
        self._ok(self.t.json("PUT", src, "RENAME", destination=dst), f"Could not rename {src} to {dst} (does the target exist?)")

    def chmod(self, path, permission, recursive=False):
        perm = str(permission).strip()
        if not _OCTAL_RE.match(perm):
            raise ValueError(f"Invalid permission '{permission}': expected 3 or 4 octal digits (e.g. 755).")
        targets = [path] + ([e.path for e in self._walk(path)] if recursive and self.stat(path).is_dir else [])
        for p in targets:
            self.t.call("PUT", self.t.url(p, "SETPERMISSION", permission=perm)).close()

    def chown(self, path, owner=None, group=None, recursive=False):
        owner = (owner or "").strip() or None
        group = (group or "").strip() or None
        if not owner and not group:
            raise ValueError("Specify at least one of owner or group.")
        targets = [path] + ([e.path for e in self._walk(path)] if recursive and self.stat(path).is_dir else [])
        for p in targets:
            self.t.call("PUT", self.t.url(p, "SETOWNER", owner=owner, group=group)).close()

    def set_replication(self, path, replication, recursive=False):
        rep = int(replication)
        if rep < 1:
            raise ValueError("Replication factor must be at least 1.")
        st = self.stat(path)
        if st.is_dir:
            if not recursive:
                raise HdfsError(f"{path} is a directory", "Enable recursive to update files inside the folder.")
            for e in self._walk(path):
                if not e.is_dir:
                    self._ok(self.t.json("PUT", e.path, "SETREPLICATION", replication=rep), f"Could not set replication on {e.path}")
            return
        self._ok(self.t.json("PUT", path, "SETREPLICATION", replication=rep), f"Could not set replication on {path}")

    def checksum(self, path):
        return self.t.checksum(path)

    def blocks(self, path):
        return self.t.blocks(path)

    def touch(self, path):
        if self.exists(path):
            now_ms = int(time.time() * 1000)
            self.t.call("PUT", self.t.url(path, "SETTIMES", modificationtime=now_ms, accesstime=now_ms)).close()
        else:
            self.t.create(path, b"", overwrite=False)

    def cp(self, src, dst, overwrite=False, progress=None):
        st = self.stat(src)
        if st.is_dir:
            raise HdfsError(f"Cannot copy directory {src}", "Copy individual files (directory copy not supported).")
        if not overwrite and self.exists(dst):
            raise AlreadyExists(f"{dst} already exists", "Enable overwrite or choose another destination.")
        if st.length == 0:
            self.t.create(dst, b"", overwrite=overwrite)
            if progress:
                progress(0, 0)
            return
        r = self.t.open(src)
        try:
            self.t.create(dst, _IterReader(r.iter_content(CHUNK), st.length, progress), overwrite=overwrite)
        finally:
            r.close()

    def head(self, path, max_bytes=65536):
        return b"".join(self.open(path, offset=0, length=int(max_bytes)))

    def tail(self, path, max_bytes=65536):
        st = self.stat(path)
        n = int(max_bytes)
        off = max(0, st.length - n)
        return b"".join(self.open(path, offset=off, length=n))

    def find(self, root="/", pattern="*"):
        return [st for st in self._walk(root) if fnmatch.fnmatch(st.name, pattern)]

    def concat(self, target, sources):
        srcs = [s.strip() for s in sources if s.strip()]
        if not srcs:
            raise ValueError("Provide at least one source path to concatenate.")
        self.t.call("POST", self.t.url(target, "CONCAT", sources=",".join(srcs))).close()

    def truncate(self, path, new_length):
        ln = int(new_length)
        if ln < 0:
            raise ValueError("Truncate length must be >= 0.")
        return bool(self.t.json("POST", path, "TRUNCATE", newlength=ln).get("boolean"))

    def put(self, local, remote, overwrite=False, replication=None, progress=None):
        import os
        if not overwrite and self.exists(remote):
            raise AlreadyExists(f"{remote} already exists", "Enable overwrite or choose another name.")
        size = os.path.getsize(local)
        if size == 0:
            self.t.create(remote, b"", overwrite, replication)
            if progress:
                progress(0, 0)
            return
        with open(local, "rb") as f:
            self.t.create(remote, _ProgressReader(f, size, progress), overwrite, replication)

    def append(self, remote, data):
        self.t.append(remote, data)

    def get(self, remote, local, progress=None):
        size = self.stat(remote).length
        r = self.t.open(remote)
        done = 0
        try:
            with open(local, "wb") as f:
                for chunk in r.iter_content(CHUNK):
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, size)
        finally:
            r.close()

    def open(self, remote, offset=None, length=None):
        """Stream bytes (generator). Use for previews: `open(p, 0, 4096)`."""
        r = self.t.open(remote, offset, length)
        try:
            yield from r.iter_content(CHUNK)
        finally:
            r.close()

    def _resolve_merge_sources(self, src, skip_empty=False):
        parts = list(src) if isinstance(src, (list, tuple)) else [s.strip() for s in str(src).split(",") if s.strip()]
        statuses = []
        for item in parts:
            st = self.stat(item)
            if st.is_dir:
                kids = sorted(self.ls(item), key=lambda e: e.name.lower())
                statuses.extend(e for e in kids if not e.is_dir and not e.name.startswith(".") and e.name != "_SUCCESS")
            else:
                statuses.append(st)
        if skip_empty:
            statuses = [st for st in statuses if st.length > 0]
        if not statuses:
            raise HdfsError(f"No source files to merge at {src}", "Ensure the folder contains files other than _SUCCESS.")
        return statuses

    def getmerge(self, src, local, add_nl=True, skip_empty=False, progress=None):
        """Merge HDFS files (or all part files inside a folder) into one Host file."""
        statuses = self._resolve_merge_sources(src, skip_empty=skip_empty)
        total = sum(st.length + (1 if add_nl and st.length > 0 else 0) for st in statuses)
        done = 0
        with open(local, "wb") as f:
            for st in statuses:
                if st.length > 0:
                    for chunk in self.open(st.path):
                        f.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                    if add_nl:
                        f.write(b"\n")
                        done += 1
                        if progress:
                            progress(done, total)
        if total == 0 and progress:
            progress(0, 0)
        return len(statuses), done

    def merge(self, src, target, add_nl=True, overwrite=False, replication=None, progress=None):
        """Stream-merge HDFS files (or folder parts) into a single target HDFS file."""
        if not overwrite and self.exists(target):
            raise AlreadyExists(f"{target} already exists", "Enable overwrite or choose another destination.")
        statuses = self._resolve_merge_sources(src, skip_empty=False)
        total = sum(st.length + (1 if add_nl and st.length > 0 else 0) for st in statuses)
        if total == 0:
            self.t.create(target, b"", overwrite=overwrite, replication=replication)
            if progress:
                progress(0, 0)
            return len(statuses), 0

        def gen():
            for st in statuses:
                if st.length > 0:
                    yield from self.open(st.path)
                    if add_nl:
                        yield b"\n"

        self.t.create(target, _IterReader(gen(), total, progress), overwrite=overwrite, replication=replication)
        return len(statuses), total

    def rmdir(self, path):
        """Remove an empty HDFS directory."""
        st = self.stat(path)
        if not st.is_dir:
            raise HdfsError(f"{path} is not a directory")
        if self.ls(path):
            raise HdfsError(f"Directory {path} is not empty", "Use rm -r to delete non-empty folders.")
        self.rm(path, recursive=False)

    @staticmethod
    def _ok(d, msg):
        if not d.get("boolean"):
            raise HdfsError(msg)
