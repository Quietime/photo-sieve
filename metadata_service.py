"""Current-first camera information, with one bounded background request."""
from collections import OrderedDict
from dataclasses import dataclass, field
import threading
import time

from PySide6.QtCore import QObject, QThreadPool, QThread, QTimer

import crashlog


@dataclass(frozen=True)
class _Batch:
    """Worker input. No references to a page, widget or mutable selection."""
    library: object
    reader: object
    photos: tuple[dict, ...]
    cancelled: threading.Event = field(default_factory=threading.Event)

    def read(self):
        if self.cancelled.is_set():
            return []
        return self.library.read_metadata_batch(self.photos, self.reader, self.cancelled)


class MetadataService(QObject):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.cache = OrderedDict()
        self.retries = {}
        self.stopped = threading.Event()
        self._batch = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.pool.setThreadPriority(QThread.Priority.LowPriority)
        self.timer = QTimer(self)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self.update)
        self.timer.start()

    @staticmethod
    def key(library, photo):
        return (str(library.database), photo['id'], photo['path'], photo['size'], photo['mtime'])

    def _selection(self):
        """Sample the active page once per update, always on its Qt thread."""
        h = self.host
        if self.stopped.is_set() or h.closed:
            return ()
        horizon = max(1, min(64, getattr(h, 'ahead_target', 9)))
        if getattr(h, 'rating_active', False):
            page = getattr(h, 'rating_page', None)
            return page.nearby_photos(horizon) if page and page.active else ()
        if h.view == 'pending' and h.stack.currentIndex() == 0:
            return h.queue[:horizon]
        return ()

    def _show(self, current):
        text = self.cache.get(current)
        if text is None:
            text = '拍摄参数暂未读到，稍后重试' if current in self.retries else '正在读取拍摄参数…'
        elif not text:
            text = '未找到拍摄参数'
        if getattr(self.host, 'rating_active', False):
            self.host.rating_page.camera_info.setText(text)
        else:
            self.host.details[1].set_text(text)

    def update(self):
        queue = self._selection()
        if not queue:
            self._cancel()
            return
        h = self.host
        library = h.library
        self._show(self.key(library, queue[0]))
        if self._batch is not None:
            # Don't queue another request. A cancelled batch yields any file locks
            # and its completion will sample the latest selection.
            batch = self._batch
            nearby = {self.key(library, photo) for photo in queue}
            if (batch.library is not library
                    or any(p['id'] in h.inflight for p in batch.photos)
                    or not any(self.key(library, p) in nearby for p in batch.photos)):
                self._cancel()
            return

        reader = h.metadata_reader
        limit = 9 if hasattr(reader, 'read_many') else 1
        now = time.monotonic()
        wanted = []
        for photo in queue:
            key = self.key(library, photo)
            if photo['id'] in h.inflight or key in self.cache or now < self.retries.get(key, (0, 0))[1]:
                continue
            wanted.append(dict(photo))
            if len(wanted) == limit:
                break
        if not wanted:
            return

        batch = self._batch = _Batch(library, reader, tuple(wanted))
        h.submit(batch.read, lambda rows: self._finish(batch, rows),
                 lambda error: self._finish(batch, (), error), self.pool, -5)

    def _finish(self, batch, rows, error=None):
        if batch is not self._batch:
            return
        self._batch = None
        if self.stopped.is_set() or self.host.closed:
            return
        if not batch.cancelled.is_set() and batch.library is self.host.library:
            # Truncated results also need backoff. Otherwise an empty read can
            # resubmit the same photo indefinitely through this completion.
            results = {self.key(batch.library, p): text for p, text in rows}
            for photo in batch.photos:
                key = self.key(batch.library, photo)
                text = results.get(key)
                if text is None:
                    self.retry(key, error or '未能读取此照片的拍摄参数')
                else:
                    self.cache[key] = text
                    self.retries.pop(key, None)
            while len(self.cache) > 256:
                self.cache.popitem(last=False)
        self.update()

    def retry(self, key, message):
        count = self.retries.get(key, (0, 0))[0] + 1
        delay = min(30, 2 ** min(count, 5))
        self.retries[key] = (count, time.monotonic() + delay)
        while len(self.retries) > 256:
            self.retries.pop(next(iter(self.retries)))
        crashlog.event('metadata_read_retry', photo_id=key[1], attempt=count,
                       retry_in=delay, error=str(message)[:500])

    def _cancel(self):
        if self._batch is not None:
            self._batch.cancelled.set()

    def clear(self):
        self._cancel()
        self.cache.clear()
        self.retries.clear()

    def shutdown(self):
        self.stopped.set()
        self.timer.stop()
        self._cancel()
        self.host.metadata_reader.close()
        self.pool.waitForDone()
