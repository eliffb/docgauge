"""State changes of processing jobs.

The job row is the source of truth. Queue messages only say "look at this job", so a lost or
repeated message is harmless.

    queued --claim--> running --succeed--> succeeded
      ^                  |-----fail------> failed
      '---retry / lease expired

`attempt` works as a fencing token: every change made by a worker names the attempt it claimed.
A worker that lost its lease no longer matches the row and cannot overwrite newer work.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app.db.models import Document, ProcessingJob, WorkspaceMember


@dataclass(frozen=True)
class ClaimedJob:
    id: UUID
    document_id: UUID
    attempt: int


class JobRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, *, document_id: UUID, config_hash: str) -> ProcessingJob:
        job = ProcessingJob(document_id=document_id, config_hash=config_hash)
        self._session.add(job)
        self._session.flush()
        return job

    def get_for_user(self, *, job_id: UUID, user_id: UUID) -> ProcessingJob | None:
        """None both when the job is missing and when the user may not see it."""
        return self._session.scalar(
            select(ProcessingJob)
            .join(Document, Document.id == ProcessingJob.document_id)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Document.workspace_id)
            .where(ProcessingJob.id == job_id, WorkspaceMember.user_id == user_id)
        )

    def latest_for_document(self, document_id: UUID) -> ProcessingJob | None:
        return self._session.scalar(
            select(ProcessingJob)
            .where(ProcessingJob.document_id == document_id)
            .order_by(ProcessingJob.created_at.desc(), ProcessingJob.id)
            .limit(1)
        )

    def running_for_documents(self, document_ids: list[UUID]) -> dict[UUID, ProcessingJob]:
        """Call only with documents that the user may see."""
        jobs = self._session.scalars(
            select(ProcessingJob)
            .where(ProcessingJob.document_id.in_(document_ids), ProcessingJob.status == "running")
            # A job read earlier in this session may have been claimed since. Without this, the
            # row matches here but the session keeps its old values (status queued, no stage).
            .execution_options(populate_existing=True)
        )
        return {job.document_id: job for job in jobs}

    def mark_dispatched(self, job_id: UUID) -> None:
        self._session.execute(
            update(ProcessingJob).where(ProcessingJob.id == job_id).values(dispatched_at=func.now())
        )

    def claim(self, job_id: UUID, *, lease: timedelta) -> ClaimedJob | None:
        """Take the job, or return None if it is not waiting. Only one worker can win."""
        row = self._session.execute(
            update(ProcessingJob)
            .where(
                ProcessingJob.id == job_id,
                ProcessingJob.status == "queued",
                ProcessingJob.available_at <= func.now(),
            )
            .values(
                status="running",
                stage="extracting",
                pages_done=0,
                pages_total=None,
                attempts=ProcessingJob.attempts + 1,
                started_at=func.coalesce(ProcessingJob.started_at, func.now()),
                lease_expires_at=func.now() + lease,
            )
            .returning(ProcessingJob.id, ProcessingJob.document_id, ProcessingJob.attempts)
        ).one_or_none()
        return ClaimedJob(row.id, row.document_id, row.attempts) if row else None

    def _update_claimed(self, job: ClaimedJob, **values: Any) -> bool:
        """False means the job is no longer ours."""
        updated = self._session.scalar(
            update(ProcessingJob)
            .where(
                ProcessingJob.id == job.id,
                ProcessingJob.status == "running",
                ProcessingJob.attempts == job.attempt,
            )
            .values(**values)
            .returning(ProcessingJob.id)
        )
        return updated is not None

    def renew(
        self, job: ClaimedJob, *, lease: timedelta, stage: str, pages_done: int, pages_total: int
    ) -> bool:
        """Report progress, which also proves that the worker is alive."""
        return self._update_claimed(
            job,
            lease_expires_at=func.now() + lease,
            stage=stage,
            pages_done=pages_done,
            pages_total=pages_total,
        )

    def succeed(self, job: ClaimedJob) -> bool:
        return self._update_claimed(
            job,
            status="succeeded",
            stage=None,
            lease_expires_at=None,
            error_code=None,
            error_message=None,
            completed_at=func.now(),
        )

    def fail(self, job: ClaimedJob, *, code: str, message: str) -> bool:
        return self._update_claimed(
            job,
            status="failed",
            lease_expires_at=None,
            error_code=code,
            error_message=message,
            completed_at=func.now(),
        )

    def retry_later(self, job: ClaimedJob, *, delay: timedelta, code: str, message: str) -> bool:
        return self._update_claimed(
            job,
            status="queued",
            stage=None,
            lease_expires_at=None,
            available_at=func.now() + delay,
            dispatched_at=None,  # the sweeper sends it once available_at has passed
            error_code=code,
            error_message=message,
        )

    def fail_abandoned(self, *, max_attempts: int) -> list[UUID]:
        """Give up on jobs whose worker died on the last attempt. Returns document ids."""
        return list(
            self._session.scalars(
                update(ProcessingJob)
                .where(
                    ProcessingJob.status == "running",
                    ProcessingJob.lease_expires_at < func.now(),
                    ProcessingJob.attempts >= max_attempts,
                )
                .values(
                    status="failed",
                    lease_expires_at=None,
                    error_code="worker_lost",
                    error_message="Processing stopped unexpectedly several times.",
                    completed_at=func.now(),
                )
                .returning(ProcessingJob.document_id)
            )
        )

    def requeue_abandoned(self) -> list[UUID]:
        """Put back jobs whose worker stopped renewing the lease. Returns job ids."""
        return list(
            self._session.scalars(
                update(ProcessingJob)
                .where(
                    ProcessingJob.status == "running",
                    ProcessingJob.lease_expires_at < func.now(),
                )
                .values(
                    status="queued",
                    stage=None,
                    lease_expires_at=None,
                    available_at=func.now(),
                    dispatched_at=None,
                )
                .returning(ProcessingJob.id)
            )
        )

    def list_undispatched(self, *, resend_after: timedelta, limit: int) -> list[UUID]:
        """Waiting jobs that have no message, or whose message seems to be lost."""
        return list(
            self._session.scalars(
                select(ProcessingJob.id)
                .where(
                    ProcessingJob.status == "queued",
                    ProcessingJob.available_at <= func.now(),
                    or_(
                        ProcessingJob.dispatched_at.is_(None),
                        ProcessingJob.dispatched_at < func.now() - resend_after,
                    ),
                )
                .order_by(ProcessingJob.available_at)
                .limit(limit)
            )
        )
