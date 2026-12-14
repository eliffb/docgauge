from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.api.deps import CurrentUser, DbSession
from app.core.exceptions import JobNotFoundError
from app.db.repositories.jobs import JobRepository

router = APIRouter(tags=["jobs"])


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    stage: str | None
    attempts: int
    error_code: str | None
    error_message: str | None


class JobDetail(JobSummary):
    document_id: UUID
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


@router.get("/jobs/{job_id}")
def get_job(job_id: UUID, user: CurrentUser, db: DbSession) -> JobDetail:
    """The state of one processing job."""
    job = JobRepository(db).get_for_user(job_id=job_id, user_id=user.id)
    if job is None:
        raise JobNotFoundError
    return JobDetail.model_validate(job)
