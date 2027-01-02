"""Container memory watch (observability step A4): warn before the host's memory limit kills the container."""

import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

CGROUP_ROOT = Path("/sys/fs/cgroup")
HIGH_SHARE = 0.85
MB = 1024 * 1024


@dataclass(frozen=True)
class MemoryUse:
    used_bytes: int
    limit_bytes: int

    @property
    def share(self) -> float:
        return self.used_bytes / self.limit_bytes

    def fields(self) -> dict[str, int]:
        return {
            "memory_used_mb": self.used_bytes // MB,
            "memory_limit_mb": self.limit_bytes // MB,
            "memory_percent": round(self.share * 100),
        }


def _read_int(path: Path) -> int | None:
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _stat(path: Path, key: str) -> int:
    try:
        for line in path.read_text().splitlines():
            name, _, value = line.partition(" ")
            if name == key and value.strip().isdigit():
                return int(value)
    except OSError:
        pass
    return 0


def read_container_memory(root: Path = CGROUP_ROOT) -> MemoryUse | None:
    """Working set (usage minus inactive file cache) and limit of this container, or None outside a limited one."""
    usage, limit = _read_int(root / "memory.current"), _read_int(root / "memory.max")
    stat, inactive_key = root / "memory.stat", "inactive_file"
    if usage is None:
        v1 = root / "memory"
        usage, limit = _read_int(v1 / "memory.usage_in_bytes"), _read_int(v1 / "memory.limit_in_bytes")
        stat, inactive_key = v1 / "memory.stat", "total_inactive_file"
    if usage is None or limit is None or limit <= 0 or limit >= 1 << 60:
        return None
    return MemoryUse(max(usage - _stat(stat, inactive_key), 0), limit)


class MemoryWatch:
    """Logs one ERROR when memory use crosses HIGH_SHARE of the limit, and one INFO when it drops back."""

    def __init__(self, root: Path = CGROUP_ROOT, high_share: float = HIGH_SHARE) -> None:
        self.root = root
        self.high_share = high_share
        self.high = False

    def start(self) -> bool:
        use = read_container_memory(self.root)
        if use is None:
            log.info("memory watch off: no container memory limit found")
            return False
        log.info("memory watch on: limit %d MB", use.limit_bytes // MB, extra={"fields": use.fields()})
        return True

    def __call__(self) -> None:
        use = read_container_memory(self.root)
        if use is None:
            return
        fields = use.fields()
        if use.share >= self.high_share and not self.high:
            self.high = True
            log.error("memory high: %d%% of the container limit", fields["memory_percent"], extra={"fields": fields})
        elif use.share < self.high_share and self.high:
            self.high = False
            log.info("memory back to normal: %d%% of the limit", fields["memory_percent"], extra={"fields": fields})
