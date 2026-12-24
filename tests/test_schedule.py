"""The lanes and the order of the work (ADR 0044), without a process where none is needed."""

import os
import signal
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context

import pytest

from mipwright.resources import forget_peak, peak_memory
from mipwright.schedule import Lanes, most_first


def worker():
    return ProcessPoolExecutor(1, mp_context=get_context("spawn"))


def no_worker():
    pytest.fail("no process is needed")


def test_the_most_work_goes_first_and_equal_work_keeps_its_order():
    assert most_first({"a": 1, "b": 3, "c": 1, "d": 3}) == ["b", "d", "a", "c"]


@pytest.mark.parametrize("number", [1, 3, 9])
def test_every_task_is_done_once(number):
    done = []
    with Lanes(number, no_worker) as lanes:
        lanes.each([], lambda lane, task: done.append(task))
        lanes.each(range(5), lambda lane, task: done.append(task))
        lanes.each([7], lambda lane, task: done.append(task))
    assert sorted(done) == [0, 1, 2, 3, 4, 7] and done[-1] == 7


def test_lanes_work_at_the_same_time():
    together = threading.Barrier(3, timeout=20)  # breaks unless three tasks wait at once

    def do(lane, task):
        together.wait()

    with Lanes(3, no_worker) as lanes:
        lanes.each(range(3), do)


def test_nothing_is_started_after_a_failure():
    done = []

    def do(lane, task):
        done.append(task)
        if task == 1:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt), Lanes(1, no_worker) as lanes:
        lanes.each(range(5), do)
    assert done == [0, 1]


def test_a_lane_goes_on_after_its_process_died():
    said = []

    def do(lane, task):
        try:
            said.append(lane.call(*task))
        except BrokenProcessPool:
            said.append("died")

    with Lanes(1, worker) as lanes:
        lanes.each([(signal.raise_signal, signal.SIGKILL), (os.getpid,)], do)
    assert said[0] == "died" and said[1] != os.getpid()


def test_after_the_last_round_no_process_is_left_even_in_a_lane_without_a_task():
    pids = []
    with Lanes(3, worker) as lanes:
        lanes.each(range(3), lambda lane, task: pids.append(lane.call(os.getpid)))
        lanes.each([0], lambda lane, task: pids.append(lane.call(os.getpid)), last=True)
        for pid in pids:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)


@pytest.mark.skipif(peak_memory() is None, reason="only Linux says it")
def test_the_peak_is_measured_anew():
    block = bytearray(200_000_000)
    high = peak_memory()
    del block
    forget_peak()
    low = peak_memory()
    assert high is not None and low is not None and high - low > 100_000_000
