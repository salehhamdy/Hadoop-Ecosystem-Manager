"""Typed HDFS errors, mapped from WebHDFS RemoteException names."""


class HdfsError(Exception):
    def __init__(self, message, hint=""):
        super().__init__(message)
        self.hint = hint


class NotFound(HdfsError):
    pass


class PermissionDenied(HdfsError):
    pass


class AlreadyExists(HdfsError):
    pass


class SafeMode(HdfsError):
    pass


class ConnectionFailed(HdfsError):
    pass


_BY_EXCEPTION = {
    "FileNotFoundException": NotFound,
    "AccessControlException": PermissionDenied,
    "SecurityException": PermissionDenied,
    "FileAlreadyExistsException": AlreadyExists,
    "SafeModeException": SafeMode,
    "ConnectException": ConnectionFailed,
    "UnknownHostException": ConnectionFailed,
    "NoRouteToHostException": ConnectionFailed,
    "SocketTimeoutException": ConnectionFailed,
    "EOFException": ConnectionFailed,
}

_HINTS = {
    NotFound: "Check the path exists.",
    PermissionDenied: "Try a different user name in the connection profile.",
    AlreadyExists: "Choose another name or enable overwrite.",
    SafeMode: "The NameNode is in safe mode (common right after start). Wait and retry.",
    ConnectionFailed: "The HDFS service or Docker container appears to be stopped or unreachable.",
}

_EXCEPTION_HINTS = {
    "PathIsNotEmptyDirectoryException": "Enable recursive delete to remove a non-empty folder.",
    "AclException": "ACLs are disabled on this cluster (dfs.namenode.acls.enabled=false).",
}

_CONN_MSG_TOKENS = ("connection refused", "connectexception", "failed on connection exception", "no route to host")


def from_remote(status, body):
    """Build a typed error from an HTTP status and parsed JSON body (may be None)."""
    exc = ((body or {}).get("RemoteException") or {})
    name = exc.get("exception", "")
    msg = exc.get("message") or f"HTTP {status}"
    cls = _BY_EXCEPTION.get(name) or {404: NotFound, 403: PermissionDenied}.get(status, HdfsError)
    if cls is HdfsError and any(tok in msg.lower() for tok in _CONN_MSG_TOKENS):
        cls = ConnectionFailed
    hint = _EXCEPTION_HINTS.get(name) or _HINTS.get(cls, "")
    return cls(f"{name or 'Error'}: {msg}", hint)
