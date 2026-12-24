"""What runs next, and where: lanes that each take the next task when they are free (ADR 0044).

The work is done in processes, one per lane. The threads only hand it out and wait for it, so that
a process that dies takes no other lane's task with it.

Nothing here knows what a task is. ``run.py`` first prepares every output in the lanes, and then
writes their files in them, the most work first.
"""

import threading
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from concurrent.futures.process import BrokenProcessPool


def most_first[T](work: Mapping[T, int]) -> list[T]:
    """The tasks by their ``work``, the most first, so that no long one starts when the others are
    nearly done. Equal ones keep their order.

    >>> most_first({"tas": 1, "thetao": 90, "pr": 1, "so": 80})
    ['thetao', 'so', 'tas', 'pr']
    """
    return sorted(work, key=lambda task: -work[task])


class Lane:
    """One worker process, started when it is first needed, and again after it died."""

    def __init__(self, new_worker: Callable[[], ProcessPoolExecutor]) -> None:
        self._new_worker = new_worker
        self._worker: ProcessPoolExecutor | None = None

    def call[**P, R](self, function: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """What ``function`` returns in the worker. ``BrokenProcessPool`` if the process died."""
        if self._worker is None:
            self._worker = self._new_worker()
        try:
            return self._worker.submit(function, *args, **kwargs).result()
        except BrokenProcessPool:
            self.close()
            raise

    def close(self) -> None:
        if self._worker is not None:
            self._worker.shutdown()
            self._worker = None


class Lanes:
    """``number`` lanes. A process that dies takes no other lane's task with it, which one pool
    for all of them would (ADR 0029). To be used in a ``with``, which ends the processes."""

    def __init__(self, number: int, new_worker: Callable[[], ProcessPoolExecutor]) -> None:
        self._lanes = [Lane(new_worker) for _ in range(number)]

    def __enter__(self) -> Lanes:
        return self

    def __exit__(self, *_: object) -> None:
        for lane in self._lanes:
            lane.close()

    def each[T](
        self, tasks: Sequence[T], do: Callable[[Lane, T], None], *, last: bool = False
    ) -> None:
        """``do`` every task, in a thread per lane, started in the order of ``tasks``. Returns when
        all are done. If one raises, or on an interrupt, no more are started. With ``last``, each
        lane ends its process when nothing is left for it, and so holds no memory while others
        work."""
        waiting = deque(tasks)
        lock, stop = threading.Lock(), threading.Event()

        def work(lane: Lane) -> None:
            while True:
                with lock:
                    task = [] if stop.is_set() or not waiting else [waiting.popleft()]
                if not task:
                    if last:
                        lane.close()
                    return
                try:
                    do(lane, task[0])
                except BaseException:
                    stop.set()
                    raise

        lanes = self._lanes if last else self._lanes[: len(tasks)]
        if not lanes:
            return
        with ThreadPoolExecutor(len(lanes)) as threads:
            try:
                for running in [threads.submit(work, lane) for lane in lanes]:
                    running.result()
            except BaseException:
                stop.set()
                raise
