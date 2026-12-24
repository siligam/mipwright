"""What a process may use, read from files laid out as the system lays them out."""

import os

import pytest

from mipwright.resources import cores, free_memory

GB = 1024**3


@pytest.fixture
def system(tmp_path):
    """Writes files below a folder that stands for ``/``."""

    def write(files):
        for name, text in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{text}\n")
        return tmp_path

    return write


@pytest.fixture
def cpus(monkeypatch):
    def give(some):
        monkeypatch.setattr(os, "sched_getaffinity", lambda pid: set(some), raising=False)

    return give


def threads(pairs):
    where = "sys/devices/system/cpu/cpu{}/topology/thread_siblings_list"
    return {where.format(cpu): f"{a},{b}" for a, b in pairs for cpu in (a, b)}


def group(path, limit, used, cache=0, name="memory.max"):
    at = f"sys/fs/cgroup/{path}"
    stat = f"anon {used - cache}\nactive_file {cache // 2}\ninactive_file {cache - cache // 2}"
    return {f"{at}/{name}": limit, f"{at}/memory.current": used, f"{at}/memory.stat": stat}


def in_group(path):
    return {"proc/self/cgroup": f"0::/{path}"}


def meminfo(free):
    return {"proc/meminfo": f"MemTotal: 999999999 kB\nMemAvailable: {free // 1024} kB"}


def test_the_threads_of_a_core_count_once(system, cpus):
    root = system(threads([(0, 128), (1, 129), (2, 130)]))
    cpus([0, 128, 1, 129])
    assert cores(root) == 2
    cpus([0, 1, 130])
    assert cores(root) == 3


def test_without_a_topology_every_cpu_is_a_core(system, cpus):
    cpus(range(5))
    assert cores(system({})) == 5


@pytest.mark.parametrize(
    ("quota", "expected"), [("max 100000", 8), ("250000 100000", 2), ("50000 100000", 1)]
)
def test_a_limit_on_the_cpu_time_holds_from_any_level(system, cpus, quota, expected):
    cpus(range(8))
    root = system(in_group("box/run") | {"sys/fs/cgroup/box/cpu.max": quota})
    assert cores(root) == expected


def test_the_memory_limit_of_a_job_is_found_above_the_own_group(system):
    # as on Levante: the step's and the task's own groups have no limit
    root = system(
        meminfo(200 * GB)
        | in_group("job_1/step_0/user/task_0")
        | group("job_1/step_0/user/task_0", "max", GB)
        | group("job_1/step_0", "max", GB)
        | group("job_1", 10 * GB, GB)
    )
    assert free_memory(root) == 9 * GB


def test_the_smallest_of_several_limits_holds(system):
    root = system(
        meminfo(200 * GB) | in_group("a/b") | group("a", 5 * GB, 3 * GB) | group("a/b", 4 * GB, GB)
    )
    assert free_memory(root) == 2 * GB


def test_what_the_system_keeps_of_read_files_is_free(system):
    root = system(meminfo(200 * GB) | in_group("a") | group("a", 10 * GB, 9 * GB, cache=8 * GB))
    assert free_memory(root) == 9 * GB


def test_the_limit_that_slows_down_counts_too(system):
    root = system(meminfo(200 * GB) | in_group("a") | group("a", 8 * GB, GB, name="memory.high"))
    assert free_memory(root) == 7 * GB


def test_nothing_is_left_when_more_than_the_limit_is_used(system):
    root = system(meminfo(200 * GB) | in_group("a") | group("a", GB, 2 * GB))
    assert free_memory(root) == 0


def test_a_computer_shared_with_others_has_what_they_left(system):
    root = system(meminfo(3 * GB) | in_group("") | group("a", GB, 0))  # not our group
    assert free_memory(root) == 3 * GB


def test_a_system_that_says_nothing(system):
    assert free_memory(system({})) is None


def test_this_computer():
    assert 1 <= cores() <= (os.cpu_count() or 1)
    free = free_memory()
    assert free is None or free > 0
