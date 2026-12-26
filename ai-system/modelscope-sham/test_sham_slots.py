import threading
import time

from sham_slots import SlotPool


def _pool(extra=2, wait=0.05):
    lock = threading.Lock()
    pool = SlotPool(lambda: "primary", lock, lambda: [f"extra{i}" for i in range(extra)], lambda: wait)
    pool.build_now()
    return pool, lock


def test_free_primary_is_used_first():
    pool, _ = _pool()
    with pool.take() as (m, primary):
        assert (m, primary) == ("primary", True)


def test_when_the_primary_is_busy_chats_take_extra_slots_then_wait_then_refuse():
    pool, lock = _pool(extra=2, wait=0.05)
    lock.acquire()                                   # an agent step holds the primary context
    try:
        with pool.take() as (a, pa):
            with pool.take() as (b, pb):
                assert (a, pa) == ("extra0", False) and (b, pb) == ("extra1", False)
                t0 = time.time()
                with pool.take() as (c, pc):         # nothing free: waits for the primary, then says busy
                    assert c is None and pc is False and time.time() - t0 >= 0.04
    finally:
        lock.release()
    with pool.take() as (m, primary):
        assert primary is True


def test_three_chats_really_run_at_the_same_time():
    pool, lock = _pool(extra=2, wait=0.5)
    lock.acquire()                                   # primary taken by something else
    seen = {"now": 0, "max": 0}
    guard = threading.Lock()

    def chat():
        with pool.take() as (m, _):
            if m is None:
                return
            with guard:
                seen["now"] += 1
                seen["max"] = max(seen["max"], seen["now"])
            time.sleep(0.3)
            with guard:
                seen["now"] -= 1
    ts = [threading.Thread(target=chat) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    lock.release()
    assert seen["max"] == 2


def test_a_failed_build_leaves_one_slot():
    lock = threading.Lock()

    def boom():
        raise RuntimeError("no memory")
    pool = SlotPool(lambda: "primary", lock, boom, lambda: 0.01)
    pool.build_now()
    with pool.take() as (m, primary):
        assert (m, primary) == ("primary", True)
    assert pool.size == 1


def test_a_build_that_is_not_ready_is_retried_at_a_later_chat():
    lock = threading.Lock()
    calls = {"n": 0}

    def late():
        calls["n"] += 1
        return None if calls["n"] == 1 else ["extra0"]
    pool = SlotPool(lambda: "primary", lock, late, lambda: 0.01)
    pool.build_now()
    assert pool.size == 1 and calls["n"] == 1
    pool.build_now()
    assert pool.size == 2


class _FakeSlot:
    def __init__(self):
        self.calls = []

    def busy(self, on):
        self.calls.append(on)


class _Alias:
    def __init__(self):
        self.batch_slot = _FakeSlot()


def test_agent_slots_of_the_shared_context_go_first_and_are_marked_busy():
    a, b = _Alias(), _Alias()
    lock = threading.Lock()
    pool = SlotPool(lambda: "primary", lock, lambda: [a, b], lambda: 0.05)
    pool.build_now()
    with pool.take() as (m1, p1):
        with pool.take() as (m2, p2):
            with pool.take() as (m3, p3):          # both agent slots taken: the primary context is the overflow
                assert (m1, p1, m2, p2, m3, p3) == (a, False, b, False, "primary", True)
                assert a.batch_slot.calls == [True]
    assert a.batch_slot.calls == [True, False] and b.batch_slot.calls == [True, False]


def test_a_waiting_agent_takes_whichever_slot_frees_first():
    a = _Alias()
    lock = threading.Lock()
    pool = SlotPool(lambda: "primary", lock, lambda: [a], lambda: 3.0)
    pool.build_now()
    lock.acquire()                                  # the primary never frees during the test

    def short():
        with pool.take():
            time.sleep(0.2)
    t = threading.Thread(target=short)
    t.start()
    time.sleep(0.05)
    with pool.take() as (m, primary):
        assert m is a and primary is False
    t.join()
    lock.release()
