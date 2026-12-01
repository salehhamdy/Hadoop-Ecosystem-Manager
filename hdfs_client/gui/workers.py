"""Run blocking HDFS calls off the UI thread."""
from PySide6.QtCore import QObject, QRunnable, Signal


class _Signals(QObject):
    ok = Signal(object)
    err = Signal(object)
    progress = Signal(object, object)


class Task(QRunnable):
    """fn(progress_cb) runs on a pool thread; results come back through signals (queued to the UI thread)."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self):
        try:
            res = self.fn(self.signals.progress.emit)
        except BaseException as e:  # surfaced to the UI, never swallowed
            self.signals.err.emit(e)
        else:
            self.signals.ok.emit(res)
