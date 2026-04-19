"""Background fetch manager — runs IMAP operations in threads,
notifies the main loop via self-pipe when tasks complete."""

import logging
import os
import threading
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger(__name__)

# Module-level instance — set by App.__init__, used by screens
instance: "BgFetchManager | None" = None


class BgFetchManager:
    """Manages background IMAP fetches with completion notification.

    Usage:
        bg = BgFetchManager()
        bg.submit(("uids", 1, "INBOX"), fetch_fn, arg1, arg2)
        # ... in main loop ...
        for key, result, error in bg.poll():
            handle(key, result, error)
        bg.shutdown()
    """

    def __init__(self, max_workers: int = 3):
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="bg-fetch")
        self._shutdown = False
        # Prevent ThreadPoolExecutor from blocking process exit:
        # remove its atexit handler that calls shutdown(wait=True)
        import atexit
        import concurrent.futures.thread as _tpe
        try:
            atexit.unregister(_tpe._python_exit)
        except Exception:
            pass
        self._pending: dict[tuple, Future] = {}
        self._completed: list[tuple[tuple, object, str | None]] = []
        self._lock = threading.Lock()  # protects _pending and _completed
        self._imap_locks: dict[int, threading.Lock] = {}
        # Self-pipe for waking main loop
        self._notify_r, self._notify_w = os.pipe()
        os.set_blocking(self._notify_r, False)
        os.set_blocking(self._notify_w, False)

    @property
    def notify_fd(self) -> int:
        """Readable fd — pass to select() in the main loop."""
        return self._notify_r

    def drain_notify(self):
        """Clear notification pipe (call after poll)."""
        try:
            os.read(self._notify_r, 256)
        except (BlockingIOError, OSError):
            pass

    def imap_lock(self, account_id: int) -> threading.Lock:
        """Get or create per-account IMAP lock."""
        if account_id not in self._imap_locks:
            self._imap_locks[account_id] = threading.Lock()
        return self._imap_locks[account_id]

    def submit(self, key: tuple, fn, *args, **kwargs):
        """Submit a background task. Replaces any existing task with same key."""
        with self._lock:
            old = self._pending.pop(key, None)
            if old and not old.done():
                old.cancel()
            future = self._executor.submit(self._run_task, key, fn, args, kwargs)
            self._pending[key] = future

    def _run_task(self, key, fn, args, kwargs):
        """Wrapper that catches exceptions and stores results."""
        if self._shutdown:
            return
        try:
            result = fn(*args, **kwargs)
            error = None
        except Exception as e:
            logger.error("bg_fetch %s failed: %s", key, e)
            result = None
            error = str(e)
        if self._shutdown:
            return
        with self._lock:
            self._pending.pop(key, None)
            self._completed.append((key, result, error))
        # Wake main loop
        try:
            os.write(self._notify_w, b"\x01")
        except (BlockingIOError, OSError):
            pass

    def poll(self) -> list[tuple[tuple, object, str | None]]:
        """Return completed tasks as [(key, result, error)]. Non-blocking."""
        with self._lock:
            items = self._completed[:]
            self._completed.clear()
        if items:
            self.drain_notify()
        return items

    def is_pending(self, key: tuple) -> bool:
        with self._lock:
            return key in self._pending

    def cancel_prefix(self, prefix: tuple):
        """Cancel all tasks whose key starts with prefix."""
        with self._lock:
            to_cancel = [k for k in self._pending if k[:len(prefix)] == prefix]
            for k in to_cancel:
                f = self._pending.pop(k, None)
                if f and not f.done():
                    f.cancel()

    def shutdown(self):
        self._shutdown = True
        with self._lock:
            for f in self._pending.values():
                f.cancel()
            self._pending.clear()
            self._completed.clear()
        self._executor.shutdown(wait=False, cancel_futures=True)
        try:
            os.close(self._notify_r)
            os.close(self._notify_w)
        except OSError:
            pass
