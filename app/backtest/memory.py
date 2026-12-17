"""Process and cache budgets for the Linux backtest runtime. No strategy-specific policy."""

from __future__ import annotations

from pathlib import Path
import sys


MIB = 1024 * 1024


def available_bytes(proc: Path = Path("/proc"), cgroups: Path = Path("/sys/fs/cgroup")) -> int:
    """Count reclaimable host memory, bounded by remaining cgroup v2 headroom."""
    available = next(int(line.split()[1]) * 1024 for line in (proc / "meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))
    for line in (proc / "self/cgroup").read_text().splitlines():
        if not line.startswith("0::"):
            continue
        group = cgroups / line[3:].lstrip("/")
        while group != cgroups and group.is_relative_to(cgroups):
            limit = group / "memory.max"
            if limit.exists() and (cap := limit.read_text().strip()) != "max":
                available = min(available, int(cap) - int((group / "memory.current").read_text()))
            group = group.parent
    return max(0, available)


def worker_budget(available: int) -> int:
    budget = available // 20
    if budget < 512 * MIB:
        raise MemoryError("可用内存不足，单次回测预算低于 512 MiB，请稍后重试")
    return budget


def price_cache_budget() -> int:
    """Account for Python, data preparation and results outside the price cache."""
    if sys.platform == "linux":
        import resource

        limit = resource.getrlimit(resource.RLIMIT_AS)[0]
        if limit != resource.RLIM_INFINITY:
            return min(limit // 5, max(0, limit - virtual_bytes() - 256 * MIB) // 2)
        return min(512 * MIB, available_bytes() // 100)
    return 128 * MIB


def virtual_bytes() -> int:
    return next(int(line.split()[1]) * 1024 for line in Path("/proc/self/status").read_text().splitlines()
                if line.startswith("VmSize:"))
