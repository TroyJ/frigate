"""The main process's C allocator settings (frigate/util/malloc.py)."""

import platform
import re
import subprocess
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

from frigate.util import malloc

IS_GLIBC = platform.libc_ver()[0] == "glibc"

# Runs in a process of its own: threads that each allocate, then the count of
# arenas glibc reports ("<heap nr=...>" in malloc_info's output).
ARENA_COUNT_PROGRAM = """
import ctypes, re, sys, tempfile, threading
sys.path.insert(0, {root!r})
from frigate.util import malloc
if {limit}:
    assert malloc.limit_arenas(2)
hold = threading.Barrier(16)
def work():
    blocks = [bytearray(64 * 1024) for _ in range(64)]
    hold.wait()
    del blocks
threads = [threading.Thread(target=work) for _ in range(16)]
[t.start() for t in threads]
[t.join() for t in threads]
libc = ctypes.CDLL("libc.so.6")
libc.fopen.restype = ctypes.c_void_p
libc.fopen.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
libc.malloc_info.argtypes = [ctypes.c_int, ctypes.c_void_p]
libc.fclose.argtypes = [ctypes.c_void_p]
with tempfile.NamedTemporaryFile(suffix=".xml") as f:
    fp = libc.fopen(f.name.encode(), b"w")
    libc.malloc_info(0, fp)
    libc.fclose(fp)
    print(len(re.findall(r"<heap nr=", open(f.name).read())))
"""


def arena_count(limit: bool) -> int:
    root = str(__import__("pathlib").Path(malloc.__file__).resolve().parents[2])
    out = subprocess.run(
        [sys.executable, "-c", ARENA_COUNT_PROGRAM.format(root=root, limit=limit)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return int(re.findall(r"\d+", out)[-1])


class TestMalloc(unittest.TestCase):
    def test_limit_arenas_sets_m_arena_max(self):
        libc = MagicMock()
        libc.mallopt.return_value = 1

        with patch("frigate.util.malloc._libc", return_value=libc):
            self.assertTrue(malloc.limit_arenas(2))

        libc.mallopt.assert_called_once_with(malloc.M_ARENA_MAX, 2)
        self.assertEqual(-8, malloc.M_ARENA_MAX)

    def test_nothing_happens_without_glibc(self):
        with patch("frigate.util.malloc._libc", return_value=None):
            self.assertFalse(malloc.limit_arenas())
            self.assertFalse(malloc.trim())

    def test_trim_thread_trims_until_stopped(self):
        stop = threading.Event()
        calls = []

        def fake_trim() -> bool:
            calls.append(1)
            if len(calls) == 3:
                stop.set()
            return True

        with patch("frigate.util.malloc.trim", side_effect=fake_trim):
            thread = malloc.MallocTrimThread(stop, interval=0.01)
            thread.start()
            thread.join(timeout=5)

        self.assertFalse(thread.is_alive())
        self.assertEqual(3, len(calls))

    @unittest.skipUnless(IS_GLIBC, "needs glibc")
    def test_trim_runs_on_glibc(self):
        # the return value says whether anything was released; either is fine
        self.assertIn(malloc.trim(), (True, False))

    @unittest.skipUnless(IS_GLIBC, "needs glibc")
    def test_sixteen_threads_stay_in_two_arenas(self):
        """The real allocator: 16 threads allocating at once."""
        self.assertLessEqual(arena_count(limit=True), 2)
        # without the limit the same program spreads over more arenas, which
        # is what this module is for (machines with one core cannot show it)
        import os

        if (os.cpu_count() or 1) >= 2:
            self.assertGreater(arena_count(limit=False), 2)


if __name__ == "__main__":
    unittest.main()
