import json
from collections.abc import Callable, Iterator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1.benchmark import get_experiment_dispatch
from app.config import get_settings
from app.db.models import (
    BenchmarkExperiment,
    BenchmarkResult,
    BenchmarkRun,
    Document,
    DocumentPage,
    User,
    Workspace,
    WorkspaceMember,
)
from app.db.repositories.documents import DocumentRepository
from app.modules.answering.service import AnswerService
from app.modules.documents.config import config_hash
from app.modules.evaluation.benchmark import (
    DatasetService,
    ExperimentRequest,
    ExperimentService,
    RunPlan,
    ceiling,
    plan_run,
)
from app.modules.evaluation.benchmark_runner import ExperimentRunner
from app.modules.evaluation.dataset import Question, SourceDocument
from app.modules.evaluation.experiment import RunConfig
from app.modules.providers.llm.base import GenerationRequest
from app.modules.providers.llm.config import ModelConfig
from app.modules.providers.llm.fake import FakeLLMProvider, cite_first_source
from app.modules.retrieval.service import RetrievalService
from tests.integration.conftest import auth_header
from tests.integration.test_evaluation import MEANING, OTHER, Embedder, add_document, question

pytestmark = pytest.mark.integration

FREE = ModelConfig(id="free", label="Free", provider="fake", model="cite")
# A fake model that is billed like a hosted one: $1 per million tokens in, $2 out.
PAID = ModelConfig(
    id="paid",
    label="Paid",
    provider="fake",
    model="cite",
    hosted=True,
    input_usd_per_mtok=1.0,
    output_usd_per_mtok=2.0,
    max_output_tokens=100,
)
UNPRICED = ModelConfig(id="unpriced", label="Unpriced", provider="fake", model="x", hosted=True)
LAW_SHA = "1" * 64
PAGES = [
    ("Kanunun amacı kişisel verileri korumaktır.", OTHER),
    ("Kurul dokuz üyeden oluşur ve görev süresi dört yıldır.", MEANING),
    ("Şikâyet altmış gün içinde yapılır.", OTHER),
]
LAW = {
    "id": "law",
    "title": "Law",
    "language": "tr",
    "url": "https://example.test/law.pdf",
    "sha256": LAW_SHA,
    "pages": 3,
    "license": "Public domain",
}
QUESTIONS = [
    question(
        "q-01",
        "Kurul kaç üyeden oluşur?",
        2,
        answer="Dokuz üyeden oluşur.",
        answer_keys=["dokuz"],
    ),
    question("q-02", "Şikâyet süresi nedir?", 3, split="test"),
    question("q-03", "Hava nasıl?", None),
]


def jsonl(questions: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in questions)


@pytest.fixture(autouse=True)
def models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "llm_models", [FREE, PAID, UNPRICED])


def add_law(db: Session, workspace: Workspace) -> UUID:
    document_id = add_document(db, workspace, PAGES)
    document = db.get(Document, document_id)
    assert document is not None
    document.checksum, document.status = LAW_SHA, "ready"
    for number, (text, _) in enumerate(PAGES, start=1):
        db.add(
            DocumentPage(
                document_id=document_id,
                page_number=number,
                extracted_text=text,
                extraction_method="native",
            )
        )
    db.flush()
    return document_id


# The API


@pytest.fixture
def owner(make_user: Callable[[], User]) -> User:
    return make_user()


@pytest.fixture
def workspace(db: Session, owner: User, make_workspace: Callable[[User], Workspace]) -> Workspace:
    workspace = make_workspace(owner)
    add_law(db, workspace)
    return workspace


@pytest.fixture
def dispatched(app: FastAPI) -> list[UUID]:
    sent: list[UUID] = []
    app.dependency_overrides[get_experiment_dispatch] = lambda: sent.append
    return sent


def new_dataset(client: TestClient, workspace: Workspace, owner: User, **changes: Any) -> str:
    response = client.post(
        f"/api/v1/workspaces/{workspace.id}/datasets",
        json={"name": "tiny", "documents": [LAW], **changes},
        headers=auth_header(owner),
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def import_questions(
    client: TestClient, dataset_id: str, owner: User, questions: list[dict[str, Any]]
) -> Any:
    return client.post(
        f"/api/v1/datasets/{dataset_id}/cases:import",
        content=jsonl(questions).encode(),
        headers={**auth_header(owner), "Content-Type": "application/x-ndjson"},
    )


def published_dataset(client: TestClient, workspace: Workspace, owner: User) -> str:
    dataset_id = new_dataset(client, workspace, owner)
    assert import_questions(client, dataset_id, owner, QUESTIONS).status_code == 200
    response = client.post(f"/api/v1/datasets/{dataset_id}/publish", headers=auth_header(owner))
    assert response.status_code == 200, response.text
    return dataset_id


def test_a_dataset_is_imported_published_and_then_frozen(
    client: TestClient, db: Session, workspace: Workspace, owner: User
) -> None:
    dataset_id = new_dataset(client, workspace, owner, description="For tests.")

    first = import_questions(client, dataset_id, owner, QUESTIONS[:2])
    # The same id again replaces the question; the order of the first import stays.
    changed = {**QUESTIONS[0], "question": "Kurul kaç kişidir?"}
    second = import_questions(client, dataset_id, owner, [QUESTIONS[2], changed])

    assert first.json() == {"added": 2, "replaced": 0, "questions": 2}
    assert second.json() == {"added": 1, "replaced": 1, "questions": 3}
    published = client.post(f"/api/v1/datasets/{dataset_id}/publish", headers=auth_header(owner))
    assert published.status_code == 200
    body = published.json()
    assert body["status"] == "published"
    assert body["questions"] == 3
    assert len(body["questions_sha256"]) == 64
    dataset = DatasetService(db).load(DatasetService(db).get(UUID(dataset_id), user_id=owner.id))
    assert [q.id for q in dataset.questions] == ["q-01", "q-02", "q-03"]
    assert dataset.questions[0].question == "Kurul kaç kişidir?"

    again = import_questions(client, dataset_id, owner, QUESTIONS[:1])
    assert again.status_code == 409
    assert again.json()["code"] == "dataset_published"
    twice = client.post(f"/api/v1/datasets/{dataset_id}/publish", headers=auth_header(owner))
    assert twice.status_code == 409
    # A change is a new version, under the same name.
    assert new_dataset(client, workspace, owner, version=2)
    same = client.post(
        f"/api/v1/workspaces/{workspace.id}/datasets",
        json={"name": "tiny", "documents": [LAW]},
        headers=auth_header(owner),
    )
    assert same.status_code == 409
    assert same.json()["code"] == "dataset_exists"


def test_an_import_with_a_bad_line_adds_nothing(
    client: TestClient, workspace: Workspace, owner: User
) -> None:
    dataset_id = new_dataset(client, workspace, owner)
    unanswerable_with_answer = {**QUESTIONS[2], "answer": "x"}

    bad_line = import_questions(client, dataset_id, owner, [QUESTIONS[0], unanswerable_with_answer])
    unknown_page = import_questions(
        client, dataset_id, owner, [question("q-09", "Hangi sayfa?", 7)]
    )
    repeated = import_questions(client, dataset_id, owner, [QUESTIONS[0], QUESTIONS[0]])

    assert bad_line.status_code == 422
    assert "line 2" in bad_line.json()["detail"]
    assert "no such page" in unknown_page.json()["detail"]
    assert "repeated in the file: q-01" in repeated.json()["detail"]
    detail = client.get(f"/api/v1/datasets/{dataset_id}", headers=auth_header(owner)).json()
    assert detail["questions"] == 0
    empty = client.post(f"/api/v1/datasets/{dataset_id}/publish", headers=auth_header(owner))
    assert empty.status_code == 422


def test_datasets_of_other_workspaces_are_not_found(
    client: TestClient,
    workspace: Workspace,
    owner: User,
    make_user: Callable[[], User],
) -> None:
    dataset_id = published_dataset(client, workspace, owner)
    stranger = make_user()

    for response in [
        client.get(f"/api/v1/datasets/{dataset_id}", headers=auth_header(stranger)),
        import_questions(client, dataset_id, stranger, QUESTIONS),
        client.post(f"/api/v1/datasets/{dataset_id}/publish", headers=auth_header(stranger)),
    ]:
        assert response.status_code == 404
    listed = client.get(
        f"/api/v1/workspaces/{workspace.id}/datasets", headers=auth_header(stranger)
    )
    assert listed.status_code == 404


def experiment(dataset_id: str, *runs: dict[str, Any], **changes: Any) -> dict[str, Any]:
    return {
        "dataset_id": dataset_id,
        "name": "prompts",
        "runs": list(runs) or [{"model": "free", "rerank": False}],
        **changes,
    }


def test_a_dry_run_estimates_and_saves_nothing(
    client: TestClient, db: Session, workspace: Workspace, owner: User, dispatched: list[UUID]
) -> None:
    dataset_id = published_dataset(client, workspace, owner)
    url = f"/api/v1/workspaces/{workspace.id}/experiments"
    runs = [{"model": "free", "rerank": False}, {"model": "paid", "rerank": False}]

    no_budget = client.post(
        url, json=experiment(dataset_id, *runs, dry_run=True), headers=auth_header(owner)
    )
    estimate = client.post(
        url,
        json=experiment(dataset_id, *runs, dry_run=True, budget_usd="0.0001", split="dev"),
        headers=auth_header(owner),
    )

    assert no_budget.status_code == 422
    assert no_budget.json()["code"] == "budget_required"
    assert estimate.status_code == 200, estimate.text
    body = estimate.json()
    assert body["questions"] == 2  # the dev questions
    free, paid = body["runs"]
    assert free["model"] == "free"
    assert Decimal(free["estimated_usd"]) == 0
    assert paid["hosted"] is True
    assert Decimal(paid["estimated_usd"]) > 0
    assert Decimal(body["estimated_usd"]) == Decimal(paid["estimated_usd"])
    assert body["within_budget"] is False
    assert db.scalars(select(BenchmarkExperiment)).all() == []
    assert dispatched == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"runs": [{"model": "nope", "rerank": False}]}, "invalid_experiment"),
        ({"runs": [{"model": "free", "rerank": False, "pages": True}]}, "invalid_experiment"),
        ({"runs": [{"model": "free"}]}, "invalid_experiment"),  # no reranker in the tests
        ({"runs": [{"model": "unpriced", "rerank": False}]}, "invalid_experiment"),
        (
            {"runs": [{"model": "free", "rerank": False, "prompt": "answer-v0"}]},
            "invalid_experiment",
        ),
        ({"runs": [{"model": "free", "rerank": False}] * 2}, "invalid_experiment"),
        ({"split": "test", "limit": 1, "name": "Not A Slug"}, "validation_error"),
    ],
)
def test_settings_that_cannot_run_are_refused_before_anything_is_saved(
    client: TestClient,
    db: Session,
    workspace: Workspace,
    owner: User,
    change: dict[str, Any],
    code: str,
) -> None:
    dataset_id = published_dataset(client, workspace, owner)

    response = client.post(
        f"/api/v1/workspaces/{workspace.id}/experiments",
        json={**experiment(dataset_id), **change},
        headers=auth_header(owner),
    )

    assert response.json()["code"] == code, response.text
    assert db.scalars(select(BenchmarkExperiment)).all() == []


def test_an_experiment_needs_a_published_dataset_and_its_documents(
    client: TestClient,
    db: Session,
    owner: User,
    make_workspace: Callable[[User], Workspace],
    workspace: Workspace,
) -> None:
    draft = new_dataset(client, workspace, owner)
    empty_workspace = make_workspace(owner)
    elsewhere = new_dataset(client, empty_workspace, owner)
    for dataset_id in [elsewhere]:
        import_questions(client, dataset_id, owner, QUESTIONS)
        client.post(f"/api/v1/datasets/{dataset_id}/publish", headers=auth_header(owner))

    not_published = client.post(
        f"/api/v1/workspaces/{workspace.id}/experiments",
        json=experiment(draft),
        headers=auth_header(owner),
    )
    no_documents = client.post(
        f"/api/v1/workspaces/{empty_workspace.id}/experiments",
        json=experiment(elsewhere),
        headers=auth_header(owner),
    )
    other_workspace = client.post(
        f"/api/v1/workspaces/{workspace.id}/experiments",
        json=experiment(elsewhere),
        headers=auth_header(owner),
    )

    assert not_published.json()["code"] == "dataset_not_published"
    assert no_documents.status_code == 409
    assert no_documents.json()["code"] == "documents_missing"
    assert "law" in no_documents.json()["detail"]
    assert other_workspace.json()["code"] == "dataset_not_found"


def test_an_experiment_is_queued_followed_and_cancelled(
    client: TestClient,
    workspace: Workspace,
    owner: User,
    dispatched: list[UUID],
    make_user: Callable[[], User],
) -> None:
    dataset_id = published_dataset(client, workspace, owner)

    created = client.post(
        f"/api/v1/workspaces/{workspace.id}/experiments",
        json=experiment(dataset_id, {"model": "free", "rerank": False, "sources": 3}),
        headers=auth_header(owner),
    )

    assert created.status_code == 201, created.text
    body = created.json()
    assert dispatched == [UUID(body["id"])]
    assert body["status"] == "queued"
    assert body["questions"] == 3
    assert [run["key"] for run in body["runs"]] == ["free-answer-v2-s3-norerank"]
    assert body["runs"][0]["done"] == 0
    url = f"/api/v1/experiments/{body['id']}"
    assert client.get(url, headers=auth_header(make_user())).status_code == 404
    cancelled = client.post(f"{url}/cancel", headers=auth_header(owner))
    assert cancelled.json()["status"] == "cancelled"
    assert client.post(f"{url}/cancel", headers=auth_header(owner)).status_code == 409
    results = client.get(f"{url}/results", headers=auth_header(owner))
    assert results.json() == {"items": [], "next_cursor": None}


# The worker


@pytest.fixture
def stored(
    sessions: sessionmaker[Session],
) -> Iterator[Callable[..., UUID]]:
    """An experiment as the API saves it, committed, for the runner's own sessions."""

    def _stored(*runs: dict[str, Any], budget: str | None = None, **changes: Any) -> UUID:
        with sessions() as session:
            owner = User(email="owner@example.com")
            session.add(owner)
            session.flush()
            workspace = Workspace(name="Runs")
            session.add(workspace)
            session.flush()
            session.add(WorkspaceMember(workspace_id=workspace.id, user_id=owner.id, role="owner"))
            add_law(session, workspace)
            datasets = DatasetService(session)
            dataset = datasets.create(
                workspace_id=workspace.id,
                user_id=owner.id,
                name="tiny",
                version=1,
                description="",
                documents=[SourceDocument.model_validate(LAW)],
            )
            datasets.import_cases(dataset, jsonl(QUESTIONS))
            datasets.publish(dataset)
            request = ExperimentRequest.model_validate(
                {
                    "dataset_id": dataset.id,
                    "name": "runs",
                    "runs": list(runs) or [{"model": "free", "rerank": False}],
                    "budget_usd": budget,
                    **changes,
                }
            )
            service = ExperimentService(session)
            plan = service.plan(request, workspace_id=workspace.id)
            created = service.create(request, plan, workspace_id=workspace.id, user_id=owner.id)
            session.commit()
            return created.id

    yield _stored


class Provider(FakeLLMProvider):
    """Cites its first source, or fails when the test says so."""

    def __init__(self, fail: Exception | None = None) -> None:
        super().__init__(cite_first_source, model="cite")
        self.fail = fail

    async def generate(self, request: GenerationRequest) -> Any:
        if self.fail:
            raise self.fail
        return await super().generate(request)


def runner(
    sessions: sessionmaker[Session], provider: Provider | None = None, **options: Any
) -> ExperimentRunner:
    fake = provider or Provider()

    def make_service(session: Session, plan: RunPlan) -> AnswerService:
        return AnswerService(
            retrieval=RetrievalService(
                session=session, embedder=Embedder(), config_hash=config_hash()
            ),
            documents=DocumentRepository(session),
            provider=fake,
            model=plan.model,
            prompt=plan.prompt,
            sources=plan.settings.sources,
            rerank=False,
        )

    return ExperimentRunner(
        sessions=sessions, make_service=make_service, git_sha="abc123", **options
    )


def results(sessions: sessionmaker[Session], experiment_id: UUID) -> list[BenchmarkResult]:
    with sessions() as session:
        return list(
            session.scalars(
                select(BenchmarkResult)
                .join(BenchmarkRun)
                .where(BenchmarkRun.experiment_id == experiment_id)
            )
        )


def state(sessions: sessionmaker[Session], experiment_id: UUID) -> BenchmarkExperiment:
    with sessions() as session:
        experiment = session.get(BenchmarkExperiment, experiment_id)
        assert experiment is not None
        session.expunge(experiment)
        return experiment


def test_every_question_of_every_run_is_answered_once(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored(
        {"model": "free", "rerank": False}, {"model": "free", "rerank": False, "sources": 1}
    )

    outcome = runner(sessions).run(experiment_id)
    again = runner(sessions).run(experiment_id)

    assert (outcome.status, outcome.answered, outcome.more) == ("completed", 6, False)
    assert again.answered == 0
    saved = results(sessions, experiment_id)
    assert len(saved) == 6
    assert all(result.error is None for result in saved)
    assert {result.record["id"] for result in saved} == {"q-01", "q-02", "q-03"}
    experiment = state(sessions, experiment_id)
    assert experiment.finished_at is not None
    assert experiment.spent_usd == 0  # a free model
    with sessions() as session:
        meta = session.scalars(select(BenchmarkRun.meta)).first()
    assert meta is not None
    assert meta["config_hash"] == config_hash()
    assert meta["git_shas"] == ["abc123"]
    assert len(meta["dataset"]["questions_sha256"]) == 64


def test_a_stopped_run_continues_where_it_was(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored()
    ticks = iter([0, 0, 0, 100, 100, 100, 100, 100])

    first = runner(sessions, slice_seconds=10, clock=lambda: next(ticks)).run(experiment_id)
    second = runner(sessions).run(experiment_id)

    assert (first.status, first.answered, first.more) == ("running", 2, True)
    assert (second.status, second.answered) == ("completed", 1)
    assert sorted(r.record["id"] for r in results(sessions, experiment_id)) == [
        "q-01",
        "q-02",
        "q-03",
    ]


def set_budget(sessions: sessionmaker[Session], experiment_id: UUID, usd: Decimal) -> None:
    with sessions() as session:
        experiment = session.get(BenchmarkExperiment, experiment_id)
        assert experiment is not None
        experiment.budget_usd = usd
        session.commit()


def first_ceiling() -> Decimal:
    """The most that the first question can cost with the paid model."""
    plan = plan_run(RunConfig(model="paid", rerank=False), [PAID], reranker=False)
    return ceiling(plan, Question.model_validate(QUESTIONS[0]))


def test_a_paid_run_stops_before_the_budget_is_spent(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored({"model": "paid", "rerank": False}, budget="1")
    # Room for the first question at its ceiling. It costs less, but not nothing, so the
    # ceiling of the second no longer fits.
    set_budget(sessions, experiment_id, first_ceiling())

    outcome = runner(sessions).run(experiment_id)

    experiment = state(sessions, experiment_id)
    assert (outcome.status, outcome.answered) == ("over_budget", 1)
    assert experiment.budget_usd is not None
    assert 0 < experiment.spent_usd <= experiment.budget_usd
    assert "could cost up to" in (experiment.error or "")
    (saved,) = results(sessions, experiment_id)
    assert saved.cost_usd == experiment.spent_usd
    assert saved.input_tokens
    assert saved.cost_usd < first_ceiling()


def test_a_budget_below_one_question_starts_nothing(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored({"model": "paid", "rerank": False}, budget="1")
    set_budget(sessions, experiment_id, first_ceiling() - Decimal("0.0001"))

    outcome = runner(sessions).run(experiment_id)

    assert (outcome.status, outcome.answered) == ("over_budget", 0)
    assert state(sessions, experiment_id).spent_usd == 0


def test_errors_are_saved_and_three_in_a_row_stop_the_experiment(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored()

    outcome = runner(sessions, Provider(fail=TimeoutError("no answer"))).run(experiment_id)

    assert outcome.status == "failed"
    experiment = state(sessions, experiment_id)
    assert "3 errors in a row" in (experiment.error or "")
    saved = results(sessions, experiment_id)
    # The unanswerable question finds sources too, so the model is asked three times.
    assert len(saved) == 3
    assert all("TimeoutError: no answer" in (result.error or "") for result in saved)


def test_a_run_does_not_continue_with_another_setting(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored()
    with sessions() as session:
        run = session.scalars(select(BenchmarkRun)).one()
        run.meta = {"prompt_sha256": "an older prompt"}
        session.commit()

    outcome = runner(sessions).run(experiment_id)

    assert outcome.status == "failed"
    assert "prompt_sha256" in (state(sessions, experiment_id).error or "")
    assert results(sessions, experiment_id) == []


def test_a_cancelled_experiment_is_not_run(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored()
    with sessions() as session:
        experiment = session.get(BenchmarkExperiment, experiment_id)
        assert experiment is not None
        ExperimentService(session).cancel(experiment)
        session.commit()

    outcome = runner(sessions).run(experiment_id)

    assert (outcome.status, outcome.answered) == ("cancelled", 0)
    assert results(sessions, experiment_id) == []


def test_controls_give_the_model_no_sources_or_the_pages_of_the_answer(
    sessions: sessionmaker[Session], stored: Callable[..., UUID]
) -> None:
    experiment_id = stored(
        {"model": "free", "rerank": False, "context": "closed_book"},
        {"model": "free", "rerank": False, "context": "oracle"},
    )
    provider = Provider()

    outcome = runner(sessions, provider).run(experiment_id)

    assert outcome.status == "completed"
    with sessions() as session:
        keys = dict(session.execute(select(BenchmarkRun.id, BenchmarkRun.key)).all())
    by_run: dict[str, dict[str, Any]] = {}
    for result in results(sessions, experiment_id):
        by_run.setdefault(keys[result.run_id], {})[result.record["id"]] = result.record
    closed = by_run["free-closed-book-v1-closedbook"]
    oracle = by_run["free-answer-v2-oracle"]
    # Closed book: asked for every question, with nothing to read.
    assert all(record["sources"] == [] for record in closed.values())
    closed_requests = [r for r in provider.requests if "<source" not in str(r.messages)]
    assert len(closed_requests) == 3
    # Oracle: exactly the pages of the evidence; the question without an answer is searched.
    assert oracle["q-01"]["sources"] == ["report.pdf p. 2"]
    assert oracle["q-02"]["sources"] == ["report.pdf p. 3"]
    assert len(oracle["q-03"]["sources"]) == 3
    assert oracle["q-01"]["retrieved"] is True


def test_experiments_are_listed_and_two_runs_compared_question_by_question(
    sessions: sessionmaker[Session], stored: Callable[..., UUID], client: TestClient
) -> None:
    experiment_id = stored(
        {"model": "free", "rerank": False, "sources": 3},
        {"model": "free", "rerank": False, "context": "closed_book"},
    )
    runner(sessions).run(experiment_id)
    with sessions() as session:
        owner = session.scalars(select(User)).one()
        workspace_id = session.scalars(select(Workspace.id)).one()
    header = auth_header(owner)
    url = f"/api/v1/experiments/{experiment_id}/compare"
    first, second = "free-answer-v2-s3-norerank", "free-closed-book-v1-closedbook"

    listed = client.get(f"/api/v1/workspaces/{workspace_id}/experiments", headers=header)
    compared = client.get(url, params={"first": first, "second": second}, headers=header)
    unknown = client.get(url, params={"first": first, "second": "nope"}, headers=header)

    assert listed.status_code == 200, listed.text
    [summary] = listed.json()["items"]
    assert (summary["name"], summary["dataset"], summary["status"]) == (
        "runs",
        "tiny v1",
        "completed",
    )
    assert summary["runs"] == [first, second]
    assert compared.status_code == 200, compared.text
    body = compared.json()
    assert [q["question_id"] for q in body["questions"]] == ["q-01", "q-02", "q-03"]
    # Without sources nothing is grounded: the second run is never better, worse where the first
    # was grounded, and the per-question rows say where.
    grounded = next(m for m in body["metrics"] if m["metric"] == "grounded")
    first_grounded = [q["question_id"] for q in body["questions"] if q["first"]["grounded"]]
    assert grounded["second"]["value"] == 0.0
    assert (grounded["better"], grounded["worse"]) == (0, len(first_grounded))
    assert first_grounded
    assert all(q["second"]["grounded"] in (False, None) for q in body["questions"])
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "run_not_found"
