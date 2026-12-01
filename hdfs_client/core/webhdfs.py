"""WebHDFS and HttpFS transports.

Data ops (CREATE/OPEN/APPEND) never follow the DataNode redirect blindly:
WebHDFS asks for `noredirect=true`, rewrites the DataNode host via `host_map`, then sends the data.
HttpFS takes the data directly (`data=true`).
"""
import time
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

import requests

from .errors import ConnectionFailed, HdfsError, from_remote

_OCTET = {"Content-Type": "application/octet-stream"}


class WebHdfs:
    transport_name = "WebHDFS"

    def __init__(self, base_url, user="root", host_map=None, timeout=30, retries=3):
        self.base = base_url.rstrip("/")
        self.user = user
        self.host_map = host_map or {}
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()

    # -- plumbing ---------------------------------------------------------
    def url(self, path, op, **params):
        path = "/" + path.lstrip("/")
        params = {"op": op, "user.name": self.user, **{k: v for k, v in params.items() if v is not None}}
        return f"{self.base}/webhdfs/v1{quote(path)}?{urlencode(params)}"

    def rewrite(self, location):
        parts = urlsplit(location)
        if parts.netloc in self.host_map:
            return urlunsplit(parts._replace(netloc=self.host_map[parts.netloc]))
        if parts.hostname in self.host_map:
            target = self.host_map[parts.hostname]
            if ":" not in target and parts.port:
                target = f"{target}:{parts.port}"
            return urlunsplit(parts._replace(netloc=target))
        return location

    def call(self, method, url, retry=False, **kw):
        """One HTTP call, typed errors. `retry` only for idempotent calls (reads, mkdirs)."""
        attempts = self.retries if retry else 1
        for i in range(attempts):
            try:
                r = self.session.request(method, url, timeout=self.timeout, allow_redirects=False, **kw)
                break
            except requests.RequestException as e:
                if i == attempts - 1:
                    raise ConnectionFailed(f"Cannot reach {urlsplit(url).netloc}: {e.__class__.__name__}", self._hint(url)) from e
                time.sleep(0.2 * 2 ** i)
        if r.status_code >= 400:
            try:
                body = r.json()
            except ValueError:
                body = None
            r.close()
            raise from_remote(r.status_code, body)
        return r

    def _hint(self, url):
        if urlsplit(url).netloc != urlsplit(self.base).netloc:
            return "DataNode hostname is not reachable from this machine: add a host map entry (e.g. datanode:9864 -> localhost:9864) or use HttpFS."
        return "Check the cluster is running and the port is published."

    def json(self, method, path, op, retry=False, **params):
        return self.call(method, self.url(path, op, **params), retry=retry).json()

    def _location(self, r):
        if r.status_code in (301, 302, 307):
            return r.headers["Location"]
        return r.json()["Location"]

    # -- data ops -----------------------------------------------------------
    def create(self, path, data, overwrite=False, replication=None):
        """`data` is a file-like or iterator; streamed, never fully loaded."""
        step1 = self.call("PUT", self.url(path, "CREATE", overwrite=str(overwrite).lower(), replication=replication, noredirect="true"))
        try:
            loc = self._location(step1)
        finally:
            step1.close()
        r = self.call("PUT", self.rewrite(loc), data=data, headers=_OCTET)
        r.close()

    def append(self, path, data):
        # Never auto-retried: a repeated append would duplicate bytes.
        step1 = self.call("POST", self.url(path, "APPEND", noredirect="true"))
        try:
            loc = self._location(step1)
        finally:
            step1.close()
        r = self.call("POST", self.rewrite(loc), data=data, headers=_OCTET)
        r.close()

    def open(self, path, offset=None, length=None):
        """Returns a streaming `requests.Response` (caller must close)."""
        step1 = self.call("GET", self.url(path, "OPEN", offset=offset, length=length, noredirect="true"), retry=True)
        try:
            loc = self._location(step1)
        finally:
            step1.close()
        return self.call("GET", self.rewrite(loc), retry=True, stream=True)

    def checksum(self, path):
        step1 = self.call("GET", self.url(path, "GETFILECHECKSUM", noredirect="true"), retry=True)
        try:
            if step1.status_code in (301, 302, 307):
                loc = step1.headers["Location"]
            else:
                body = step1.json()
                if "FileChecksum" in body:
                    return body["FileChecksum"]
                loc = body["Location"]
        finally:
            step1.close()
        r = self.call("GET", self.rewrite(loc), retry=True)
        try:
            return r.json()["FileChecksum"]
        finally:
            r.close()

    def blocks(self, path):
        return self.json("GET", path, "GETFILEBLOCKLOCATIONS", retry=True)["BlockLocations"]["BlockLocation"]


class HttpFs(WebHdfs):
    transport_name = "HttpFS"

    def create(self, path, data, overwrite=False, replication=None):
        r = self.call("PUT", self.url(path, "CREATE", overwrite=str(overwrite).lower(), replication=replication, data="true"), data=data, headers=_OCTET)
        r.close()

    def append(self, path, data):
        r = self.call("POST", self.url(path, "APPEND", data="true"), data=data, headers=_OCTET)
        r.close()

    def open(self, path, offset=None, length=None):
        return self.call("GET", self.url(path, "OPEN", offset=offset, length=length), retry=True, stream=True)

    def checksum(self, path):
        return self.json("GET", path, "GETFILECHECKSUM", retry=True)["FileChecksum"]

    def blocks(self, path):
        raise HdfsError(
            "Block locations are only available via WebHDFS (HttpFS does not support GETFILEBLOCKLOCATIONS).",
            "Switch profile transport to webhdfs or use fsck.",
        )


__all__ = ["WebHdfs", "HttpFs", "HdfsError"]
