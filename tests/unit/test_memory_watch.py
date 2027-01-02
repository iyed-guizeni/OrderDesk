import logging
from pathlib import Path

import pytest

from orderdesk.observability.memory import MB, MemoryWatch, read_container_memory

LIMIT = 512 * MB


def _cgroup_v2(root: Path, current: int, limit: str = str(LIMIT), inactive_file: int = 0) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "memory.current").write_text(f"{current}\n")
    (root / "memory.max").write_text(f"{limit}\n")
    (root / "memory.stat").write_text(f"anon 1\ninactive_file {inactive_file}\nactive_file 2\n")
    return root


def test_reads_the_working_set_and_limit_from_cgroup_v2(tmp_path: Path) -> None:
    root = _cgroup_v2(tmp_path, current=400 * MB, inactive_file=40 * MB)

    use = read_container_memory(root)

    assert use is not None
    assert (use.used_bytes, use.limit_bytes) == (360 * MB, LIMIT)
    assert use.fields() == {"memory_used_mb": 360, "memory_limit_mb": 512, "memory_percent": 70}


def test_reads_cgroup_v1(tmp_path: Path) -> None:
    v1 = tmp_path / "memory"
    v1.mkdir()
    (v1 / "memory.usage_in_bytes").write_text(str(300 * MB))
    (v1 / "memory.limit_in_bytes").write_text(str(LIMIT))
    (v1 / "memory.stat").write_text(f"cache 5\ntotal_inactive_file {20 * MB}\n")

    use = read_container_memory(tmp_path)

    assert use is not None and use.used_bytes == 280 * MB


@pytest.mark.parametrize("limit", ["max", str(1 << 62)])
def test_no_limit_means_nothing_to_watch(tmp_path: Path, limit: str) -> None:
    assert read_container_memory(_cgroup_v2(tmp_path, current=100 * MB, limit=limit)) is None


def test_outside_a_container_there_is_nothing_to_read(tmp_path: Path) -> None:
    assert read_container_memory(tmp_path) is None
    assert MemoryWatch(tmp_path).start() is False


def test_one_error_when_memory_gets_high_and_one_info_when_it_drops(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="orderdesk.observability.memory")
    watch = MemoryWatch(_cgroup_v2(tmp_path, current=200 * MB))
    assert watch.start()

    for current in (200, 450, 460, 470, 300, 310):
        _cgroup_v2(tmp_path, current=current * MB)
        watch()

    levels = [(record.levelname, record.getMessage()) for record in caplog.records]
    assert levels == [
        ("INFO", "memory watch on: limit 512 MB"),
        ("ERROR", "memory high: 88% of the container limit"),
        ("INFO", "memory back to normal: 59% of the limit"),
    ]
    error = caplog.records[1]
    assert error.fields == {"memory_used_mb": 450, "memory_limit_mb": 512, "memory_percent": 88}
