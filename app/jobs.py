"""Cola 1-GPU de trabajos en serie (F3a).

Un unico hilo daemon ejecuta los jobs en el orden de submit: el engine es
single-GPU y no admite concurrencia. Una excepcion en un job pasa a estado
``error`` sin matar al worker. Solo stdlib; sin red ni GPU.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from typing import Any, Callable

from app.engine import EngineError

_FINISHED = ("done", "error", "cancelled")


class JobQueue:
    """Cola FIFO con un worker daemon y estado por job."""

    def __init__(self, run_job: Callable[[dict], None]) -> None:
        if not callable(run_job):
            raise EngineError("JobQueue requiere un run_job invocable")
        self._run_job = run_job
        # La misma condición protege la fila y el estado. None señala el cierre.
        self._queue: deque[str | None] = deque()
        self._condition = threading.Condition()
        self._records: dict[str, dict[str, Any]] = {}
        self._thread: threading.Thread | None = None
        self._worker_busy = False

    def submit(self, job: dict) -> str:
        """Encola ``job`` y devuelve su id ``uuid4().hex``; el worker va en orden."""
        job_id = uuid.uuid4().hex
        with self._condition:
            self._records[job_id] = {"job": job, "status": "queued", "error": None}
            self._queue.append(job_id)
            self._condition.notify_all()
        return job_id

    def status(self, job_id: str) -> str:
        """Estado del trabajo. EngineError si no existe."""
        with self._condition:
            return self._record(job_id)["status"]

    def is_idle(self) -> bool:
        """También espera a los trabajos retenidos y al cierre de uno cancelado."""
        with self._condition:
            return not self._worker_busy and all(
                rec["status"] in _FINISHED for rec in self._records.values()
            )

    def active_jobs(self) -> dict[str, str]:
        """Instantánea en orden de ejecución, seguida de los trabajos retenidos."""
        with self._condition:
            items = {jid: "running" for jid, rec in self._records.items() if rec["status"] == "running"}
            items.update((jid, "queued") for jid in self._queue if jid is not None)
            items.update((jid, "paused") for jid, rec in self._records.items() if rec["status"] == "paused")
            return items

    def pause(self, job_id: str) -> bool:
        """Retira de la fila un trabajo que todavía no ha tomado el worker."""
        with self._condition:
            record = self._record(job_id)
            if record["status"] != "queued":
                return False
            self._queue.remove(job_id)
            record["status"] = "paused"
            self._condition.notify_all()
            return True

    def resume(self, job_id: str) -> bool:
        """Devuelve un trabajo retenido al final de la fila, una sola vez."""
        with self._condition:
            record = self._record(job_id)
            if record["status"] != "paused":
                return False
            self._queue.append(job_id)
            record["status"] = "queued"
            self._condition.notify_all()
            return True

    def cancel(self, job_id: str, *, running: bool = False) -> bool:
        """La cancelación de un trabajo ya iniciado requiere confirmación del motor."""
        with self._condition:
            record = self._record(job_id)
            allowed = ("running",) if running else ("queued", "paused")
            if record["status"] not in allowed:
                return False
            if record["status"] == "queued":
                self._queue.remove(job_id)
            record["status"] = "cancelled"
            self._condition.notify_all()
            return True

    def result(self, job_id: str) -> BaseException | None:
        """Excepcion guardada del job o None; EngineError si el id no existe."""
        with self._condition:
            return self._record(job_id)["error"]

    def wait(self, job_id: str, timeout: float | None = None) -> str:
        """Espera al estado final y lo devuelve; al agotar ``timeout`` da el actual."""
        deadline = None if timeout is None else time.monotonic() + float(timeout)
        with self._condition:
            record = self._record(job_id)
            while record["status"] not in _FINISHED:
                if deadline is None:
                    self._condition.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(remaining)
            return record["status"]

    def start(self) -> None:
        """Arranca el worker si no esta vivo; idempotente."""
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(
                target=self._worker, name="waifu-job-queue", daemon=True
            )
            self._thread.start()

    def stop(self) -> None:
        """Marca el final y espera a que el worker drene la cola; idempotente."""
        with self._condition:
            thread = self._thread
            if thread is None or not thread.is_alive():
                self._thread = None
                return
            self._queue.append(None)
            self._condition.notify_all()
        if thread is not threading.current_thread():
            thread.join()
        with self._condition:
            if self._thread is thread:
                self._thread = None

    def _record(self, job_id: str) -> dict:
        record = self._records.get(job_id)
        if record is None:
            raise EngineError(f"job desconocido: {job_id!r}")
        return record

    def _worker(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: bool(self._queue))
                job_id = self._queue.popleft()
                if job_id is None:
                    return
                record = self._record(job_id)
                record["status"] = "running"
                self._worker_busy = True
                job = record["job"]
                self._condition.notify_all()
            error = None
            try:
                self._run_job(job)
            except BaseException as exc:
                error = exc
            with self._condition:
                self._worker_busy = False
                if record["status"] == "running":
                    record["status"] = "error" if error is not None else "done"
                    record["error"] = error
                self._condition.notify_all()


__all__ = ["JobQueue"]
