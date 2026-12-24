"""What runs next, and where: lanes that each take the next task when they are free (ADR 0044),
as long as there is memory for it (ADR 0045).

The work is done in processes, one per lane, so that a process that dies takes no other lane's task
with it. One loop hands it out and waits for it, so everything it calls is called one at a time.

Nothing here knows what a task is. ``run.py`` first prepares every output in the lanes, and then
writes their files in them, the most work first.
"""

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from threading import Thread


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
        self._ending: list[Thread] = []

    def start[R](self, call: Callable[[], R]) -> Future[R]:
        """Start ``call`` in the worker."""
        if self._worker is not None:
            try:
                return self._worker.submit(call)
            except BrokenProcessPool:  # it died while it had nothing to do
                self.end()
        self._worker = self._new_worker()
        return self._worker.submit(call)

    def end(self) -> None:
        """End the process, if there is one. It takes a moment, so ``ended`` waits for it."""
        if self._worker is not None:
            self._ending.append(Thread(target=self._worker.shutdown))
            self._ending[-1].start()
            self._worker = None

    def ended(self) -> None:
        while self._ending:
            self._ending.pop().join()


class Lanes:
    """``number`` lanes. A process that dies takes no other lane's task with it, which one pool
    for all of them would (ADR 0029). To be used in a ``with``, which ends the processes.

    With ``memory``, tasks run at the same time only while what they need together is at most that
    many bytes. One that needs more than that runs alone."""

    def __init__(
        self,
        number: int,
        new_worker: Callable[[], ProcessPoolExecutor],
        memory: int | None = None,
    ) -> None:
        self._lanes = [Lane(new_worker) for _ in range(number)]
        self._memory = memory

    def __enter__(self) -> Lanes:
        return self

    def __exit__(self, *_: object) -> None:
        self._end(self._lanes)

    def _end(self, lanes: Sequence[Lane]) -> None:
        for lane in lanes:
            lane.end()
        for lane in lanes:
            lane.ended()

    def each[T, R](
        self,
        tasks: Sequence[T],
        call: Callable[[T], Callable[[], R] | None],
        done: Callable[[T, R], None],
        died: Callable[[T, bool], None],
        needs: Callable[[T], int] = lambda _: 0,
        *,
        last: bool = False,
    ) -> None:
        """Do every task in the order of ``tasks``, and return when all are done.

        ``call`` says what a worker runs for a task, just before it is started, or None to leave it
        out. ``done`` gets what that returned. ``needs`` is the memory of a task: the next one waits
        until there is enough, and none overtakes it, or a large one could wait until the end.

        If a process died, which is what happens when the memory runs out, its task is started once
        more after all others, with no other process there. ``died`` is told, with False when it
        died for the second time and is given up.

        If one of these raises, or on an interrupt, no more tasks are started. With ``last``, a
        lane ends its process when nothing is left for it, and so holds no memory while others
        work."""
        waiting, again = deque(tasks), deque[T]()
        free = list(self._lanes)
        running: dict[Future[R], tuple[Lane, T, bool]] = {}

        def fits(task: T) -> bool:
            if self._memory is None or not running:
                return True
            return needs(task) + sum(needs(t) for _, t, _ in running.values()) <= self._memory

        def start(task: T, first: bool) -> None:
            if (work := call(task)) is not None:
                lane = free.pop()
                running[lane.start(work)] = lane, task, first

        while waiting or again or running:
            while waiting and free and fits(waiting[0]):
                start(waiting.popleft(), True)
            if waiting or last:
                for lane in free:
                    lane.end()
            if not running:
                if again:
                    self._end(self._lanes)
                    start(again.popleft(), False)
                if not running:
                    continue
            for future in wait(running, return_when=FIRST_COMPLETED).done:
                lane, task, first = running.pop(future)
                free.append(lane)
                try:
                    result = future.result()
                except BrokenProcessPool:
                    lane.end()
                    if first:
                        again.append(task)
                    died(task, first)
                else:
                    done(task, result)
        if last:
            self._end(self._lanes)
