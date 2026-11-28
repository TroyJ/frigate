"""Keep the C allocator from holding memory the main process has freed (glibc).

glibc gives each thread its own pool of memory (an "arena", up to 8 per core)
and does not hand a pool's freed memory back to the system unless it is at the
pool's end. Frigate's main process has many threads, and every API thread
opens its own SQLite connection with its own page cache; when the thread ends
the cache is freed into that thread's arena and stays there. Each burst of API
requests (browsing recordings) fills more arenas, so the process grows in
steps and does not shrink.

Two measures, both for the main process only:

- limit_arenas() caps the number of arenas, so memory one thread freed is
  reused by the next thread instead of sitting in an arena of its own;
- MallocTrimThread calls malloc_trim() every few minutes, which gives whole
  free pages inside the arenas back to the system.

Neither does anything on a C library that is not glibc.
"""

import ctypes
import logging
import threading
from multiprocessing.synchronize import Event as MpEvent

logger = logging.getLogger(__name__)

# from <malloc.h>
M_ARENA_MAX = -8

DEFAULT_MAX_ARENAS = 2
DEFAULT_TRIM_INTERVAL = 300  # seconds


def _libc() -> ctypes.CDLL | None:
    """glibc, or None when the C library has no mallopt/malloc_trim."""
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.mallopt.argtypes = [ctypes.c_int, ctypes.c_int]
        libc.mallopt.restype = ctypes.c_int
        libc.malloc_trim.argtypes = [ctypes.c_size_t]
        libc.malloc_trim.restype = ctypes.c_int
        return libc
    except (OSError, AttributeError):
        return None


def limit_arenas(max_arenas: int = DEFAULT_MAX_ARENAS) -> bool:
    """Cap the number of malloc arenas of this process.

    Call it before the process starts its threads: arenas that already exist
    stay. Returns True when the C library took the setting."""
    libc = _libc()

    if libc is None:
        return False

    # mallopt returns 1 on success
    return bool(libc.mallopt(M_ARENA_MAX, max_arenas) == 1)


def trim() -> bool:
    """Give free memory inside the arenas back to the system.

    Returns True when some memory was released."""
    libc = _libc()

    if libc is None:
        return False

    return bool(libc.malloc_trim(0) == 1)


class MallocTrimThread(threading.Thread):
    """Calls trim() every `interval` seconds until `stop_event` is set."""

    def __init__(
        self, stop_event: MpEvent, interval: float = DEFAULT_TRIM_INTERVAL
    ) -> None:
        super().__init__(name="malloc_trim", daemon=True)
        self.stop_event = stop_event
        self.interval = interval

    def run(self) -> None:
        while not self.stop_event.wait(self.interval):
            try:
                trim()
            except Exception:
                logger.exception("malloc_trim failed; the trim thread is stopping")
                return
