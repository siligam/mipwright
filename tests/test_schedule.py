"""The lanes, the order of the work (ADR 0044) and the memory it may use (ADR 0045)."""

import mmap
import os
import signal
import time
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from functools import partial
from multiprocessing import get_context
from typing import cast

import pytest

from mipwright import schedule
from mipwright.resources import forget_peak, peak_memory
from mipwright.schedule import Lanes, most_first


def worker():
    return ProcessPoolExecutor(1, mp_context=get_context("spawn"))


def not_died(task, again):
    pytest.fail(f"{task} died")


class ByHand:
    """Workers without processes: a task is finished, or killed, when the test's plan says so."""

    def __init__(self, monkeypatch, order=(), killed=()):
        self.order, self.killed = list(order), list(killed)
        self.futures, self.together, self.said = {}, [], []
        monkeypatch.setattr(schedule, "wait", self.wait)

    def worker(self):
        return cast(ProcessPoolExecutor, self)

    def submit(self, task):
        self.futures[task()] = future = Future()
        self.together.append(sorted(self.futures))
        return future

    def shutdown(self):
        pass

    def wait(self, running, return_when):
        there = [t for t in self.order if t in self.futures] or list(self.futures)
        future = self.futures.pop(there[0])
        if there[0] in self.killed:
            self.killed.remove(there[0])
            future.set_exception(BrokenProcessPool())
        else:
            future.set_result(there[0])
        return type("Finished", (), {"done": {future}})

    def each(self, number, tasks, memory=None, needs=lambda _: 0):
        with Lanes(number, self.worker, memory) as lanes:
            lanes.each(
                tasks,
                lambda task: lambda: task,
                lambda task, result: self.said.append(result),
                lambda task, again: self.said.append((task, again)),
                needs,
            )
        return self.together


def test_the_most_work_goes_first_and_equal_work_keeps_its_order():
    assert most_first({"a": 1, "b": 3, "c": 1, "d": 3}) == ["b", "d", "a", "c"]


@pytest.mark.parametrize("number", [1, 3, 9])
def test_every_task_is_done_once(monkeypatch, number):
    hand = ByHand(monkeypatch)
    hand.each(number, [])
    hand.each(number, range(5))
    assert sorted(hand.said) == [0, 1, 2, 3, 4]
    assert max(map(len, hand.together)) == min(number, 5)


def test_tasks_run_together_while_their_memory_is_enough(monkeypatch):
    hand = ByHand(monkeypatch, order="bacde")
    needs = {"a": 5, "b": 4, "c": 3, "d": 2, "e": 1}
    together = hand.each(9, "abcde", 10, needs.__getitem__)
    # b makes room for c; d waits for a, and e doesn't overtake it
    assert together == [["a"], ["a", "b"], ["a", "c"], ["a", "c", "d"], ["c", "d", "e"]]


def test_one_that_needs_more_than_there_is_runs_alone(monkeypatch):
    hand = ByHand(monkeypatch)
    assert hand.each(9, "abc", 10, {"a": 50, "b": 6, "c": 4}.__getitem__) == [
        ["a"],
        ["b"],
        ["b", "c"],
    ]


def test_a_killed_one_is_tried_again_after_the_others_and_alone(monkeypatch):
    hand = ByHand(monkeypatch, killed="ab")
    together = hand.each(2, "abcd")
    assert together[-2:] == [["a"], ["b"]]
    assert hand.said == [("a", True), ("b", True), "c", "d", "a", "b"]


def test_one_that_is_killed_twice_is_given_up(monkeypatch):
    hand = ByHand(monkeypatch, killed="aa")
    hand.each(2, "ab")
    assert hand.said == [("a", True), "b", ("a", False)]


def test_a_task_can_be_left_out(monkeypatch):
    hand = ByHand(monkeypatch)
    with Lanes(2, hand.worker) as lanes:
        lanes.each(
            range(4),
            lambda task: (lambda: task) if task % 2 else None,
            lambda task, result: hand.said.append(result),
            not_died,
        )
    assert hand.said == [1, 3]


def test_nothing_is_started_after_a_failure(monkeypatch):
    hand, seen = ByHand(monkeypatch), []

    def done(task, result):
        seen.append(task)
        if task == 1:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt), Lanes(1, hand.worker) as lanes:
        lanes.each(range(5), lambda task: lambda: task, done, not_died)
    assert seen == [0, 1] and len(hand.together) == 2


def test_a_lane_goes_on_after_its_process_died():
    said = []
    calls = [partial(signal.raise_signal, signal.SIGKILL), os.getpid]
    with Lanes(1, worker) as lanes:
        lanes.each(
            [0, 1],
            calls.__getitem__,
            lambda task, result: said.append(task),
            lambda task, again: said.append((task, again)),
        )
    assert said == [(0, True), 1, (0, False)]


def test_a_process_that_died_with_nothing_to_do_is_replaced():
    pids = []

    def done(task, pid):
        pids.append(pid)
        if task == 0:
            os.kill(pid, signal.SIGKILL)
            time.sleep(0.5)  # until its lane can know

    with Lanes(1, worker) as lanes:
        lanes.each([0, 1], lambda _: os.getpid, done, not_died)
    assert len(set(pids)) == 2


def test_after_the_last_round_no_process_is_left_even_in_a_lane_without_a_task():
    pids = []
    with Lanes(3, worker) as lanes:
        for tasks, last in ((range(3), False), ([0], True)):
            lanes.each(
                tasks,
                lambda _: os.getpid,
                lambda task, pid: pids.append(pid),
                not_died,
                last=last,
            )
        for pid in pids:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)


@pytest.mark.skipif(peak_memory() is None, reason="only Linux says it")
def test_the_peak_is_measured_anew():
    # Straight from the system: a bytearray may get memory that earlier tests have freed but the
    # process still holds, and then it uses no more with the block than without it.
    with mmap.mmap(-1, 200_000_000) as block:
        for start in range(0, len(block), mmap.PAGESIZE):
            block[start] = 1
        high = peak_memory()
    forget_peak()
    low = peak_memory()
    assert high is not None and low is not None and high - low > 100_000_000
