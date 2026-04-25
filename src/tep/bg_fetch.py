"""Background fetch manager — runs IMAP operations in threads,
notifies the main loop via self-pipe when tasks complete."""

import logging
import os
import threading
import time as _time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor

logger = logging.getLogger(__name__)

# Separate queue log
_qlog = None

def _queue_log(msg: str):
    global _qlog
    if _qlog is None:
        from pathlib import Path
        from tep.config import get_cache_dir
        log_path = get_cache_dir() / "queue.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        _qlog = open(str(log_path), "a", encoding="utf-8")
    ts = _time.strftime("%H:%M:%S")
    _qlog.write(f"{ts} {msg}\n")
    _qlog.flush()

# Module-level instance — set by App.__init__, used by screens
instance: "BgFetchManager | None" = None


class BgFetchManager:
    """Manages background IMAP fetches with completion notification.

    IMAP tasks use submit_imap() which ensures only one task per account
    runs at a time. Other tasks queue without blocking worker threads.

    Usage:
        bg = BgFetchManager()
        bg.submit_imap(("uids", 1, "INBOX"), 1, fetch_fn, arg1)
        for key, result, error in bg.poll():
            handle(key, result, error)
        bg.shutdown()
    """

    def __init__(self, max_workers: int = 3):
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="bg-fetch")
        self._shutdown = False
        # Remove atexit handler that calls shutdown(wait=True)
        import atexit
        import concurrent.futures.thread as _tpe
        try:
            atexit.unregister(_tpe._python_exit)
        except Exception:
            pass
        self._pending: dict[tuple, Future] = {}
        self._completed: list[tuple[tuple, object, str | None]] = []
        self._lock = threading.Lock()  # protects _pending, _completed, _imap_queues
        # Per-account IMAP task queues: only one runs at a time,
        # others wait in deque (not in thread pool)
        self._imap_queues: dict[int, deque] = {}  # account_id → deque of (key, fn, args, kwargs)
        self._imap_running: dict[int, bool] = {}   # account_id → True if a task is running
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

    def submit(self, key: tuple, fn, *args, **kwargs):
        """Submit a background task (non-IMAP). Runs immediately in thread pool."""
        _queue_log(f"[submit] {key} add to pool")
        with self._lock:
            old = self._pending.pop(key, None)
            if old and not old.done():
                old.cancel()
                _queue_log(f"[submit] {key} cancelled old")
            future = self._executor.submit(self._run_task, key, fn, args, kwargs)
            self._pending[key] = future

    def submit_imap(self, key: tuple, account_id: int, fn, *args,
                    urgent: bool = False, **kwargs):
        """Submit an IMAP task. Only one task per account runs at a time.
        urgent=True puts the task at the front of the queue."""
        with self._lock:
            # Skip if same task is already running or queued
            old = self._pending.get(key)
            if old and not old.done():
                _queue_log(f"[imap] acc={account_id} {key} skip (already running)")
                return  # task already running, don't duplicate
            # Remove placeholder from pending if exists
            self._pending.pop(key, None)
            # Remove from queue if re-submitting
            if account_id in self._imap_queues:
                self._imap_queues[account_id] = deque(
                    item for item in self._imap_queues[account_id]
                    if item[0] != key)

            if not self._imap_running.get(account_id):
                # No task running — start immediately
                self._imap_running[account_id] = True
                future = self._executor.submit(
                    self._run_imap_task, account_id, key, fn, args, kwargs)
                self._pending[key] = future
                _queue_log(f"[imap] acc={account_id} {key} start immediate")
            else:
                # Queue: urgent → front, normal → back
                queue = self._imap_queues.setdefault(account_id, deque())
                item = (key, fn, args, kwargs)
                pos = "front" if urgent else "back"
                _queue_log(f"[imap] acc={account_id} {key} add to queue ({pos}, depth={len(queue)+1})")
                if urgent:
                    queue.appendleft(item)
                else:
                    queue.append(item)
                self._pending[key] = Future()  # placeholder

    def _run_imap_task(self, account_id, key, fn, args, kwargs):
        """Run one IMAP task, then start next from queue."""
        _queue_log(f"[imap] acc={account_id} {key} start working")
        try:
            self._run_task(key, fn, args, kwargs)
        finally:
            _queue_log(f"[imap] acc={account_id} {key} end working")
            self._dispatch_next_imap(account_id)

    def _dispatch_next_imap(self, account_id):
        """Start next queued IMAP task for account, if any."""
        with self._lock:
            queue = self._imap_queues.get(account_id)
            if queue:
                key, fn, args, kwargs = queue.popleft()
                self._pending.pop(key, None)
                self._imap_running[account_id] = True
                future = self._executor.submit(
                    self._run_imap_task, account_id, key, fn, args, kwargs)
                self._pending[key] = future
                _queue_log(f"[imap] acc={account_id} {key} dispatched from queue ({len(queue)} left)")
            else:
                self._imap_running[account_id] = False

    def _run_task(self, key, fn, args, kwargs):
        """Wrapper that catches exceptions and stores results."""
        if self._shutdown:
            return
        try:
            result = fn(*args, **kwargs)
            error = None
        except Exception as e:
            logger.error("bg_fetch %s failed: %s", key, e)
            _queue_log(f"[task] {key} ERROR: {e}")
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

    def has_pending_prefix(self, prefix: tuple) -> bool:
        """Check if any task with key starting with prefix is pending."""
        with self._lock:
            return any(k[:len(prefix)] == prefix for k in self._pending)

    def is_pending(self, key: tuple) -> bool:
        with self._lock:
            return key in self._pending

    def pending_count(self) -> int:
        """Number of tasks currently pending (running + queued)."""
        with self._lock:
            return len(self._pending)

    def cancel_prefix(self, prefix: tuple):
        """Cancel all tasks whose key starts with prefix."""
        with self._lock:
            to_cancel = [k for k in self._pending if k[:len(prefix)] == prefix]
            if to_cancel:
                _queue_log(f"[cancel] prefix={prefix} cancelling {len(to_cancel)}: {to_cancel}")
            for k in to_cancel:
                f = self._pending.pop(k, None)
                if f and not f.done():
                    f.cancel()
            # Also remove from imap queues
            for aid, queue in self._imap_queues.items():
                self._imap_queues[aid] = deque(
                    item for item in queue
                    if item[0][:len(prefix)] != prefix)

    def shutdown(self):
        self._shutdown = True
        with self._lock:
            for f in self._pending.values():
                f.cancel()
            self._pending.clear()
            self._completed.clear()
            self._imap_queues.clear()
            self._imap_running.clear()
        self._executor.shutdown(wait=False, cancel_futures=True)
        try:
            os.close(self._notify_r)
            os.close(self._notify_w)
        except OSError:
            pass
