"""ExportQueue: runs export jobs in the background, a few at a time.

Jobs live in export.db, so closing the page does not stop them; the
password for the zip is only kept in memory until the package is written
(a job interrupted by a backend restart therefore fails and can be
requested again). Finished packages are deleted after export.keep_hours.
"""
from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path
from typing import Any

from .collect import Collector, now_text
from .pack import pack

LOGGER = logging.getLogger("matrix_bridge.module.export")


class ExportQueue:
    def __init__(self, module: Any, folder: Path):
        self.module = module
        self.folder = folder
        self.passwords: dict[str, str] = {}
        self.queue: asyncio.Queue[str] = asyncio.Queue()
        self.workers: list[asyncio.Task[None]] = []

    def start(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        store = self.module.store
        for job in store.jobs_with_status("queued", "running"):
            store.update_export(job["id"], status="failed", finished=time.time(),
                                error="后台重启，任务已中断（请重新导出）")
        self.purge()
        for index in range(self.module.options.max_parallel):
            self.workers.append(asyncio.create_task(self._worker(), name=f"export-{index}"))

    async def stop(self) -> None:
        for task in self.workers:
            task.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        self.workers.clear()

    def submit(self, job_id: str, password: str) -> None:
        self.passwords[job_id] = password
        self.queue.put_nowait(job_id)

    def position(self, job_id: str) -> int:
        """1-based place in the waiting line (0 when not waiting)."""
        waiting = list(self.queue._queue)  # noqa: SLF001 - read-only peek
        return waiting.index(job_id) + 1 if job_id in waiting else 0

    def purge(self) -> int:
        """Deletes expired packages (and leftovers of failed jobs)."""
        store, now, removed = self.module.store, time.time(), 0
        for job in store.jobs_with_status("done"):
            if job["expires"] and job["expires"] <= now:
                (self.folder / job["file"]).unlink(missing_ok=True)
                store.update_export(job["id"], status="expired", file="")
                removed += 1
        for leftover in self.folder.glob("*.staging"):
            if leftover.stem not in self.passwords:
                shutil.rmtree(leftover, ignore_errors=True)
        return removed

    async def _worker(self) -> None:
        while True:
            job_id = await self.queue.get()
            try:
                await self._run(job_id)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                LOGGER.exception("数据导出 %s 失败", job_id)
                self.module.store.update_export(job_id, status="failed", finished=time.time(),
                                             error=f"{type(error).__name__}: {error}"[:300])
            finally:
                self.passwords.pop(job_id, None)
                shutil.rmtree(self.folder / f"{job_id}.staging", ignore_errors=True)

    async def _run(self, job_id: str) -> None:
        store = self.module.store
        job = store.export_job(job_id)
        password = self.passwords.get(job_id)
        if job is None or password is None:
            return
        store.update_export(job_id, status="running", started=time.time(), progress=0, step="准备中")
        staging = self.folder / f"{job_id}.staging"
        uuid = ""
        website = self.module.website()
        auth = website.auth_server()
        if auth is not None:
            try:
                uuid = str((await website.request(auth["serverId"], "web.player", {"player": job["name"]})).get("uuid", ""))
            except Exception:
                pass
        collector = Collector(website, job["name"], uuid, staging, job["contents"], job["formats"],
                              self.module.options.step_delay)
        steps = collector.steps()
        total = len(steps) + 1
        for index, step in enumerate(steps):
            store.update_export(job_id, progress=round(index / total * 100, 1), step=step.label)
            await step.run()
        store.update_export(job_id, progress=round(len(steps) / total * 100, 1), step="加密打包")
        manifest = {
            "meta": {"name": job["name"], "uuid": uuid, "created": now_text(), "title": website.site_title,
                     "version": website.version, "contents": job["contents"], "formats": job["formats"]},
            "files": collector.result.files, "warnings": collector.result.warnings,
        }
        stamp = time.strftime("%Y%m%d-%H%M")
        filename = f"{job_id}.zip"
        size = await asyncio.to_thread(pack, staging, self.folder / filename, password, manifest)
        now = time.time()
        store.update_export(job_id, status="done", progress=100, step="完成", finished=now,
                            expires=now + self.module.options.keep_seconds, file=filename, size=size,
                            error="；".join(collector.result.warnings)[:500])
        LOGGER.info("%s 的数据导出完成（%d 个文件，%.0f KB，%s）", job["name"], len(collector.result.files),
                    size / 1024, stamp)
