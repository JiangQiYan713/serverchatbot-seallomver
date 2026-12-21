"""The bot backend itself in 服务器性能历史 (2.11.0-beta.3), shown to owners only.

Unlike a game server it has no TPS or entities; what matters is its own CPU and memory, the network
(the route detection of ``vpnlist``: the Matrix latency of the route in use, its probe targets, how
many routes work) and how much room the program, its data, configs and logs take.

CPU and memory come from /proc on Linux (elsewhere: the process CPU only). Folder sizes are walked in
a thread at most every SIZE_EVERY seconds; the last result is reported in between.
"""
from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Any

SERVER_ID = "@backend"
SIZE_EVERY = 30 * 60
SPLIT = {"MCwebsite": ("web/share",)}   # 2.11.0-beta.5: module data folders measured on their own
MB = 1024 * 1024


def folder_size(path: Path, skip: frozenset[Path] = frozenset()) -> int:
    total = 0
    try:
        entries = list(os.scandir(path))
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if Path(entry.path) not in skip:
                    total += folder_size(Path(entry.path), skip)
            else:
                total += entry.stat().st_size
        except OSError:
            continue
    return total


def _proc_cpu() -> tuple[float, float] | None:
    """(busy, total) jiffies of the whole machine, Linux only."""
    try:
        with open("/proc/stat", encoding="ascii") as stat:
            fields = [float(v) for v in stat.readline().split()[1:]]
    except (OSError, ValueError):
        return None
    idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
    return sum(fields) - idle, sum(fields)


def _cores(last: dict[int, tuple[float, float]]) -> tuple[dict[str, float], dict[int, tuple[float, float]]]:
    """Per core of the machine: core:<n> busy % since ``last``, pin:<n> when this process may only use some
    cores, mainCore = the core the main thread last ran on (2.11.0-beta.4, Linux)."""
    result: dict[str, float] = {}
    now: dict[int, tuple[float, float]] = {}
    try:
        with open("/proc/stat", encoding="ascii") as stat:
            for line in stat:
                if not (line.startswith("cpu") and line[3:4].isdigit()):
                    continue
                parts = line.split()
                fields = [float(v) for v in parts[1:]]
                idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
                core = int(parts[0][3:])
                now[core] = (sum(fields) - idle, sum(fields))
                if core in last and now[core][1] > last[core][1]:
                    result[f"core:{core}"] = (now[core][0] - last[core][0]) / (now[core][1] - last[core][1]) * 100
        allowed = os.sched_getaffinity(0)
        if allowed and len(allowed) < len(now):
            result.update({f"pin:{core}": 1.0 for core in allowed})
        with open("/proc/self/stat", encoding="ascii") as own:      # the main thread's id is the process id
            fields = own.read().rsplit(")", 1)[1].split()
        result["mainCore"] = float(fields[36])
    except (OSError, ValueError, IndexError, AttributeError):
        pass
    return result, now


def _memory() -> tuple[float | None, float | None]:
    """(this process's resident memory, the machine's memory) in MB."""
    rss = total = None
    try:
        with open("/proc/self/statm", encoding="ascii") as statm:
            rss = int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / MB
        with open("/proc/meminfo", encoding="ascii") as meminfo:
            for line in meminfo:
                if line.startswith("MemTotal:"):
                    total = int(line.split()[1]) / 1024
                    break
    except (OSError, ValueError, AttributeError, IndexError):
        pass
    return rss, total


class BackendSampler:
    def __init__(self, root: Path, data: list[Path], configs: list[Path], modules: Path | None, logs: Path):
        self.root, self.data, self.configs, self.modules, self.logs = root, data, configs, modules, logs
        self._cpu_at: tuple[float, float, tuple[float, float] | None] | None = None
        self._sizes: dict[str, float] = {}
        self._core_times: dict[int, tuple[float, float]] = {}
        self._sized_at = 0.0
        self._sizing = False

    @classmethod
    def from_layout(cls, layout: Any, config_base: Path) -> "BackendSampler":
        import app   # the shell's package: backend/app/__init__.py

        root = Path(app.__file__).resolve().parent.parent
        if layout is not None and getattr(layout, "split", False):
            dac = layout.data_and_config
            data = sorted(p for p in dac.glob("data_*") if p.is_dir())
            configs = sorted(p for p in dac.glob("*.y*ml") if p.is_file())
            modules = layout.module_dir
        else:
            base = config_base
            data = [root / "data"]
            configs = sorted(p for p in base.glob("config*.y*ml") if p.is_file())
            modules = getattr(layout, "module_dir", root / "module")
        return cls(root, data, configs, modules, root / "logs")

    # ------------------------------------------------------------ sizes

    def _module_data(self) -> dict[str, Path]:
        """Each module's data folder (data_<module>; the old layout: data/<module>)."""
        result = {}
        for folder in self.data:
            if folder.name.startswith("data_"):
                result[folder.name[5:]] = folder
            elif folder.is_dir():
                result.update({p.name: p for p in folder.iterdir() if p.is_dir() and not p.is_symlink()})
        return result

    def _measure_sizes(self) -> dict[str, float]:
        data = sum(folder_size(p) for p in self.data)
        parts = {}
        for name, path in sorted(self._module_data().items()):
            size = folder_size(path)
            for sub in SPLIT.get(name, ()):     # e.g. the website's shared files: a line of their own
                part = folder_size(path / sub) if (path / sub).is_dir() else 0
                parts[f"data:{name}/{Path(sub).name}"[:45]] = part / MB
                size -= part
            parts[f"data:{name[:40]}"] = size / MB
        configs = sum(p.stat().st_size for p in self.configs if p.exists())
        logs = folder_size(self.logs) if self.logs.is_dir() else 0
        modules = folder_size(self.modules) if self.modules and self.modules.is_dir() else 0
        # the program: everything under the backend folder that is not data, configs, logs or modules
        skip = frozenset([*self.data, self.logs, *([self.modules] if self.modules else []),
                          self.root / "DataAndConfig", self.root / "data"])
        program = folder_size(self.root, skip) - sum(p.stat().st_size for p in self.configs
                                                     if p.exists() and p.parent == self.root)
        return {"programMb": program / MB, "moduleMb": modules / MB, "dataMb": data / MB,
                "configMb": configs / MB, "logsMb": logs / MB, **parts}

    async def _refresh_sizes(self) -> None:
        try:
            self._sizes = await asyncio.to_thread(self._measure_sizes)
        finally:
            self._sized_at = time.time()
            self._sizing = False

    # ------------------------------------------------------------ one sample

    def sample(self, route_monitor: Any, connected: int) -> dict[str, float]:
        result: dict[str, float] = {"mcLinks": float(connected)}
        now, cpu_time = time.monotonic(), time.process_time()
        machine = _proc_cpu()
        if self._cpu_at is not None:
            then, then_cpu, then_machine = self._cpu_at
            cores = os.cpu_count() or 1
            if now > then:
                result["cpuProcess"] = max(0.0, (cpu_time - then_cpu) / (now - then) / cores * 100)
            if machine and then_machine and machine[1] > then_machine[1]:
                result["cpuSystem"] = (machine[0] - then_machine[0]) / (machine[1] - then_machine[1]) * 100
        self._cpu_at = (now, cpu_time, machine)
        result["cores"] = float(os.cpu_count() or 1)
        cores, self._core_times = _cores(self._core_times)
        result.update(cores)
        rss, total = _memory()
        if rss is not None:
            result["memUsedMb"] = rss
        if total is not None:
            result["memMaxMb"] = total
        if route_monitor is not None and route_monitor.results:
            results = route_monitor.results
            result["routesOk"] = float(sum(1 for r in results if r.ok))
            result["routesTotal"] = float(len(results))
            current = next((r for r in results if r.proxy == route_monitor.current), None)
            if current is not None and current.latency_ms is not None:
                result["matrixMs"] = float(current.latency_ms)
            for name, latency in (current.extras if current is not None else ()):
                if latency is not None:
                    result[f"probe:{str(name)[:20]}"] = float(latency)
        result.update(self._sizes)
        if not self._sizing and time.time() - self._sized_at > SIZE_EVERY:
            self._sizing = True
            self._task = asyncio.ensure_future(self._refresh_sizes())
        return result
