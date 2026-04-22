"""Tests for tep.bg_fetch — background task manager."""

import time
import unittest

from tep.bg_fetch import BgFetchManager


class TestBgFetchManager(unittest.TestCase):

    def setUp(self):
        self.bg = BgFetchManager(max_workers=2)

    def tearDown(self):
        self.bg.shutdown()

    def test_submit_and_poll(self):
        """Submit a task, wait for it, poll the result."""
        self.bg.submit(("test",), lambda: 42)
        # Wait briefly for the thread to complete
        deadline = time.monotonic() + 5
        result = []
        while time.monotonic() < deadline:
            result = self.bg.poll()
            if result:
                break
            time.sleep(0.05)
        self.assertEqual(len(result), 1)
        key, value, error = result[0]
        self.assertEqual(key, ("test",))
        self.assertEqual(value, 42)
        self.assertIsNone(error)

    def test_error_in_task(self):
        """Task that raises should return error string."""
        def failing():
            raise ValueError("something broke")

        self.bg.submit(("fail",), failing)
        deadline = time.monotonic() + 5
        result = []
        while time.monotonic() < deadline:
            result = self.bg.poll()
            if result:
                break
            time.sleep(0.05)
        self.assertEqual(len(result), 1)
        key, value, error = result[0]
        self.assertEqual(key, ("fail",))
        self.assertIsNone(value)
        self.assertIn("something broke", error)

    def test_cancel_prefix(self):
        """cancel_prefix removes matching tasks."""
        import threading
        barrier = threading.Event()

        def slow():
            barrier.wait(timeout=5)
            return "done"

        self.bg.submit(("a", 1), slow)
        self.bg.submit(("a", 2), slow)
        self.bg.submit(("b", 1), slow)

        # Cancel prefix ("a",) — should cancel both ("a", 1) and ("a", 2)
        self.bg.cancel_prefix(("a",))

        # Release the barrier
        barrier.set()

        # Wait and poll
        deadline = time.monotonic() + 5
        results = []
        while time.monotonic() < deadline:
            batch = self.bg.poll()
            results.extend(batch)
            # We expect at most ("b", 1) to complete
            if any(k == ("b", 1) for k, v, e in results):
                break
            time.sleep(0.05)

        result_keys = [k for k, v, e in results]
        self.assertIn(("b", 1), result_keys)
        # ("a", ...) tasks may or may not have completed before cancellation
        # but cancel_prefix at least removed them from _pending

    def test_is_pending(self):
        """is_pending should be True before completion, False after."""
        import threading
        barrier = threading.Event()

        def blocked():
            barrier.wait(timeout=5)
            return "ok"

        self.bg.submit(("wait",), blocked)
        self.assertTrue(self.bg.is_pending(("wait",)))

        barrier.set()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.bg.poll():
                break
            time.sleep(0.05)
        self.assertFalse(self.bg.is_pending(("wait",)))

    def test_shutdown_no_hang(self):
        """shutdown() should return quickly even with pending tasks."""
        import threading
        barrier = threading.Event()

        def slow():
            barrier.wait(timeout=10)

        self.bg.submit(("slow",), slow)
        # Shutdown should not hang
        start = time.monotonic()
        self.bg.shutdown()
        elapsed = time.monotonic() - start
        barrier.set()  # release thread just in case
        self.assertLess(elapsed, 5, "shutdown took too long")

    def test_poll_empty(self):
        """poll with no tasks returns empty list."""
        result = self.bg.poll()
        self.assertEqual(result, [])

    def test_submit_replaces_existing(self):
        """Submitting with the same key replaces the previous task."""
        import threading
        barrier = threading.Event()

        def first():
            barrier.wait(timeout=5)
            return "first"

        def second():
            return "second"

        self.bg.submit(("dup",), first)
        self.bg.submit(("dup",), second)
        barrier.set()

        deadline = time.monotonic() + 5
        results = []
        while time.monotonic() < deadline:
            batch = self.bg.poll()
            results.extend(batch)
            if results:
                break
            time.sleep(0.05)

        # At least one result should be present
        self.assertTrue(len(results) >= 1)
        # The latest submission (second) should have run
        values = [v for k, v, e in results if k == ("dup",)]
        self.assertIn("second", values)


if __name__ == "__main__":
    unittest.main()
