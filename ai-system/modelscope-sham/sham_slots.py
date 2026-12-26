"""Several chats at once on ONE Sham host (owner's rule: many users on one server, never "one request at a time").

The host's `_LOCK` still protects the primary llama.cpp context (every other endpoint, agent steps and tools, uses it). The chat endpoints now also own EXTRA slots: more
llama.cpp contexts over the SAME mapped weights (the file is mmap-ed, so the extra memory is only each context's KV cache). A chat takes the primary context when it is free,
else a free extra slot, else waits for whichever frees first. Since 2026-12-26 the extra slots are sequences of ONE shared context (sham_batch.py),
so the agents working together are decoded in one batch. Measured with the 4 contexts of one 110M GGUF in four threads: the same tokens as one context decoding the four
prompts one after the other (the outputs are identical), and not slower on 4 cores.
"""
from __future__ import annotations

import contextlib
import threading
import time
from typing import Any, Callable, Iterator


class SlotPool:
    def __init__(self, primary: Callable[[], Any], primary_lock: threading.Lock, build_extra: Callable[[], "list[Any] | None"], wait: Callable[[], float]):
        self._primary = primary
        self._lock = primary_lock
        self._build = build_extra
        self._wait = wait
        self._extra: list[tuple[Any, threading.Lock]] = []
        self._built = False
        self._init = threading.Lock()
        self._started = False

    def build_now(self) -> None:
        with self._init:
            if self._built:
                return
            try:
                made = self._build()
                if made is None:                  # the fast copy is not ready yet (the host is still starting): try again at a later chat
                    self._started = False
                    return
                self._extra = [(m, threading.Lock()) for m in made]
            except Exception as exc:  # noqa: BLE001  (a failed build leaves the host as it was: one slot)
                print(f"sham_slots: extra slots not built ({type(exc).__name__}: {str(exc)[:160]})", flush=True)
                self._extra = []
            self._built = True

    def _ensure_extra(self) -> None:
        """The extra contexts are built once, in the background: a chat never waits for the build, it just uses the slots that exist at that moment."""
        if self._built or self._started:
            return
        self._started = True
        threading.Thread(target=self.build_now, daemon=True, name="sham-slots-build").start()

    @property
    def size(self) -> int:
        return 1 + len(self._extra)

    @contextlib.contextmanager
    def take(self) -> Iterator[tuple[Any, bool]]:
        """Yields (model, is_primary); (None, False) when every slot stayed busy for the whole wait.

        With the shared agent context (sham_batch.py) the extra slots go FIRST: everything working at the same moment then decodes in one batch on one server.
        The primary context is the overflow slot (and stays free for pictures, sound and the heads). Without it the primary goes first, as before."""
        self._ensure_extra()
        deadline = None
        while True:
            batched = any(getattr(m, "batch_slot", None) is not None for m, _ in self._extra)
            for model, lk in ([*self._extra, (None, self._lock)] if batched else [(None, self._lock), *self._extra]):
                if not lk.acquire(blocking=False):
                    continue
                slot = getattr(model, "batch_slot", None)
                try:
                    if slot is not None:
                        slot.busy(True)          # the scheduler waits a few ms for this agent's token, so that it travels with the others
                    if model is None:
                        yield self._primary(), True
                    else:
                        yield model, False
                finally:
                    if slot is not None:
                        slot.busy(False)
                    lk.release()
                return
            if deadline is None:
                deadline = time.monotonic() + self._wait()
            if time.monotonic() >= deadline:
                yield None, False
                return
            time.sleep(0.02)                     # any slot that frees first is taken, not only the primary
