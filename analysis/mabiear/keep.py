"""What is worked out of a file and depends on nothing else is kept inside the process, for the calls that follow (``io.kept``).

- Nothing is written to disk, and a reply never says whether something was kept.
- The objects held for it, values, keys and the order they stand in, never take more than ``ROOM + SMALL_ROOM`` bytes: every entry is
  charged at least what it takes before it is let in. What was used longest ago goes first. A value that does not fit is not kept: it is
  worked out again by every call that needs it.
- Values up to ``SMALL`` bytes (levels, silent stretches, features) have a room of their own, so that the sound of a long recording does
  not push out what took many times as long to work out.
- A kept value never changes: its arrays are read-only, and it may hold nothing that could be changed in place (a list, a dict).
"""
from __future__ import annotations

import sys
import threading
from collections import OrderedDict
from typing import Any

ROOM = 224 << 20
SMALL_ROOM = 32 << 20
SMALL = 2 << 20
ORDER = 256             # the most a place in the order takes: a table that has grown for more entries than it holds is made anew
ENTRY = ORDER + 256     # bytes charged for an entry beside its key and its value: its place, and the row that holds them
FRAME = 2048            # bytes of a room that are left for the store itself
PLAIN = (bool, int, float, str, bytes)


def _taken(x: Any) -> int:
    """The bytes of one object by itself, rounded up as an allocator does."""
    return sys.getsizeof(x) + 16


def frozen(value: Any, own: bool = True) -> tuple[Any, int]:
    """(value, the bytes of it and of all it holds, an object that is held twice counted twice): its arrays read-only and, with ``own``, no
    longer views of a larger one, which would stay in memory with them."""
    import numpy as np

    if value is None or isinstance(value, (*PLAIN, np.generic)):
        return value, _taken(value)
    if isinstance(value, np.ndarray):
        if own and value.base is not None:
            value = value.copy(order="K")
        value.setflags(write=False)
        return value, value.nbytes + 256
    if isinstance(value, tuple):
        got = [frozen(v, own) for v in value]
        return tuple(v for v, _ in got), _taken(value) + sum(n for _, n in got)
    if hasattr(value, "__dict__") and not isinstance(value, type):
        size = _taken(value) + _taken(vars(value))
        for k, v in vars(value).items():
            v, n = frozen(v, own)
            setattr(value, k, v)
            size += _taken(k) + n
        return value, size
    raise TypeError(f"a kept value may not hold a {type(value).__name__}")


class Kept:
    """key -> value, the last one used the last to go. Safe for several threads: two that miss the same key both work it out."""

    def __init__(self, room: int = ROOM, small_room: int = SMALL_ROOM, small: int = SMALL):
        self.room, self.small = {False: room, True: small_room}, small
        self.rows: dict[bool, OrderedDict] = {False: OrderedDict(), True: OrderedDict()}
        self.used = {False: 0, True: 0}
        self.lock = threading.Lock()

    def get(self, key: tuple) -> tuple[bool, Any]:
        with self.lock:
            for rows in self.rows.values():
                if key in rows:
                    rows.move_to_end(key)
                    return True, rows[key][0]
        return False, None

    def put(self, key: tuple, value: Any) -> Any:
        """The value as it is kept, or as it is when it does not fit."""
        size = frozen(key, own=False)[1] + frozen(value, own=False)[1] + ENTRY
        small = size <= self.small
        room = self.room[small] - FRAME
        fits = size <= room
        if fits:
            value = frozen(value)[0]
        with self.lock:
            self._drop(key)
            if fits:
                rows = self.rows[small]
                while self.used[small] + size > room:
                    self.used[small] -= rows.popitem(last=False)[1][1]
                if sys.getsizeof(rows) > ORDER * len(rows) + FRAME // 2:
                    rows = self.rows[small] = OrderedDict(rows)
                rows[key] = value, size
                self.used[small] += size
        return value

    def _drop(self, key: tuple) -> None:
        for small, rows in self.rows.items():
            if key in rows:
                self.used[small] -= rows.pop(key)[1]

    def clear(self) -> None:
        with self.lock:
            for small, rows in self.rows.items():
                rows.clear()
                self.used[small] = 0

    def bytes(self) -> int:
        with self.lock:
            return sum(self.used.values())


KEPT = Kept()
