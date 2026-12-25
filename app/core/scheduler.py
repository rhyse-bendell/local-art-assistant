"""Background job queues: one CPU worker and one GPU worker, independent of each other."""

import errno
import logging
import queue
import threading
from collections.abc import Callable

from shared.catalog import CatalogError

from ..backends.comfy_client import ComfyCanceled, ComfyError
from ..backends.comfy_runtime import ComfyRuntime
from . import pictures
from .imaging import ImageError
from .jobs import Job, JobCanceled, execute
from .metadata import now_iso
from .projects import CANCELED, COMPLETED, FAILED, RUNNING, ProjectError

log = logging.getLogger(__name__)
FINISHED = {COMPLETED, FAILED, CANCELED}


class RunScheduler:
    """`listener(job)` is called from worker threads whenever a job changes."""

    def __init__(self, runtime: ComfyRuntime, listener: Callable[[Job], None], execute=execute):
        self.runtime = runtime
        self.listener = listener
        self._execute = execute
        self._active: list[Job] = []
        self._lock = threading.Lock()
        self._queues = {False: queue.Queue(), True: queue.Queue()}  # keyed by uses_gpu
        self._threads = [threading.Thread(target=self._work, args=(q,), daemon=True, name=name)
                         for name, q in (("cpu-worker", self._queues[False]), ("gpu-worker", self._queues[True]))]
        for thread in self._threads:
            thread.start()

    def submit(self, jobs: list[Job]) -> None:
        for job in jobs:
            job.notify = self._tell
            if job.uses_gpu:
                job.run.update(stage="AI queued", durable=False)
            with self._lock:
                self._active.append(job)
            self._tell(job)
            self._queues[job.uses_gpu].put(job)

    def active(self) -> list[Job]:
        with self._lock:
            return list(self._active)

    def cancel_all(self) -> int:
        """Ask every unfinished job to stop. Finished results are never touched."""
        jobs = self.active()
        for job in jobs:
            job.canceled.set()
        for job in jobs:
            if job.run.status == RUNNING:
                job.run.log("Cancellation requested")
                self._tell(job, "Cancellation requested")
        return len(jobs)

    def shutdown(self, timeout: float = 20) -> None:
        self.cancel_all()
        for q in self._queues.values():
            q.put(None)
        for thread in self._threads:
            thread.join(timeout)

    # ---- worker side ---------------------------------------------------------------

    def _tell(self, job: Job, stage: str | None = None) -> None:
        if stage:
            job.run.data["stage"] = stage
        try:
            self.listener(job)
        except Exception:
            log.exception("Job listener failed")

    def _work(self, jobs: queue.Queue) -> None:
        while (job := jobs.get()) is not None:
            try:
                self._run(job)
            except Exception:  # e.g. the disk is full and even the status can't be saved
                log.exception("Could not record the result of run %s", job.run.id)
                job.run.data.update(status=FAILED, stage="Failed", error="The result couldn't be saved. Check the disk.")
            finally:
                with self._lock:
                    self._active.remove(job)
                self._tell(job)

    def _run(self, job: Job) -> None:
        run = job.run
        try:
            job.checkpoint()
            run.update(status=RUNNING, started_at=now_iso(), durable=False)
            self._execute(job, self.runtime)
            run.log("Complete")
            job.project.complete_run(run)
            self._copy_picture(job)
        except (JobCanceled, ComfyCanceled):
            run.log("Canceled")
            run.update(status=CANCELED, stage="Canceled", completed_at=now_iso())
        except Exception as exc:
            expected = isinstance(exc, (ComfyError, CatalogError, ImageError, ProjectError, ValueError, OSError))
            (log.warning if expected else log.exception)("Run %s failed: %s", run.id, exc)
            message = _readable(exc)
            try:
                run.log(f"Failed: {message}")
            except OSError:
                pass
            run.update(status=FAILED, stage="Failed", error=message, completed_at=now_iso())

    @staticmethod
    def _copy_picture(job: Job) -> None:
        """The result is already safe, so a problem with its copy never makes it fail."""
        try:
            pictures.keep(job.project, job.run)
        except Exception as exc:
            log.warning("The picture of %s couldn't be copied to the pictures folder: %s", job.run.id, exc)


def _readable(exc: Exception) -> str:
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "The disk is full. Free some space, then run this again."
    if isinstance(exc, ImageError):
        return f"This photo can't be read: {exc}."
    if isinstance(exc, MemoryError):
        return "There wasn't enough memory for this photo. Close other apps and run it again."
    return str(exc) or type(exc).__name__
