"""Experiments: several settings, defined in a YAML file, measured on the same questions.

Each run writes one line per answered question to a JSONL file as soon as the answer is there.
If the run stops (the laptop sleeps, the model server falls over, Ctrl+C), starting it again
skips the questions that have a line. A run continues only with the same dataset, prompt, model
and pipeline; otherwise its results would mix two settings.

An error (time-out, API error) is saved like an answer and counted as wrong, and the error rate
is reported on its own: leaving errors out would make an unreliable setting look better.
"""

import json
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from statistics import median
from typing import Annotated, Any, Self

import httpx2
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.modules.evaluation.dataset import Context, Dataset, Slug
from app.modules.evaluation.reports import Share, score_report, share, values


class ExperimentError(Exception):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


CLOSED_BOOK_PROMPT = "closed-book-v1"


class RunConfig(_Strict):
    model: str
    prompt: str = ""  # empty: the current prompt (or the pages or closed-book prompt)
    sources: Annotated[int, Field(ge=1, le=20)] = 5
    rerank: bool = True
    repair: bool = False
    pages: bool = False
    context: Context = "retrieval"

    @model_validator(mode="after")
    def _closed_book_has_nothing_to_read(self) -> Self:
        if self.context == "closed_book" and (self.pages or self.repair):
            raise ValueError("closed_book gives no sources: no pages, nothing to repair")
        return self

    @property
    def searches(self) -> bool:
        """Oracle searches too, for the questions without an answer: they have no pages."""
        return self.context != "closed_book"

    def prompt_version(self, current: str, pages_prompt: str) -> str:
        if self.prompt:
            return self.prompt
        if self.context == "closed_book":
            return CLOSED_BOOK_PROMPT
        return pages_prompt if self.pages else current

    def key(self, prompt_version: str) -> str:
        """The run's file name: readable, and the same for the same setting."""
        if self.context == "closed_book":
            return f"{self.model}-{prompt_version}-closedbook"
        if self.context == "oracle":
            return (
                f"{self.model}-{prompt_version}-oracle"
                f"{'-repair' if self.repair else ''}{'-pages' if self.pages else ''}"
            )
        return (
            f"{self.model}-{prompt_version}-s{self.sources}"
            f"{'' if self.rerank else '-norerank'}{'-repair' if self.repair else ''}"
            f"{'-pages' if self.pages else ''}"
        )

    def fingerprint(self) -> dict[str, Any]:
        """The setting as the meta of a run keeps it. Without the default context, so that runs
        started before there was one can continue."""
        return self.model_dump(exclude={"context"} if self.context == "retrieval" else set())


class ExperimentConfig(_Strict):
    name: Slug
    description: str = ""
    dataset: Path  # relative to the YAML file
    limit: Annotated[int, Field(ge=1)] | None = None
    runs: Annotated[list[RunConfig], Field(min_length=1)]


def load_experiment(path: Path) -> ExperimentConfig:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        config = ExperimentConfig.model_validate(raw)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ExperimentError(f"{path.name}: {exc}") from exc
    return config.model_copy(update={"dataset": (path.parent / config.dataset).resolve()})


# What must not change while a run continues. The commit may: it is recorded per session.
FIXED = ("dataset", "settings", "model", "prompt_sha256", "config_hash", "embedding_model")


class RunStore:
    """The files of one run: <key>.jsonl with the answers and <key>.meta.json."""

    def __init__(self, folder: Path, key: str) -> None:
        self.answers = folder / f"{key}.jsonl"
        self.meta = folder / f"{key}.meta.json"

    def records(self) -> list[dict[str, Any]]:
        if not self.answers.exists():
            return []
        lines = self.answers.read_text(encoding="utf-8").splitlines()
        # A line cut off by a crash is not an answer; the question is asked again.
        records = []
        for line in lines:
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
        return records

    def done(self) -> set[str]:
        return {record["id"] for record in self.records()}

    def start(self, meta: Mapping[str, Any], git_sha: str | None) -> None:
        """Writes the setting, or checks that it is the one the run started with."""
        self.meta.parent.mkdir(parents=True, exist_ok=True)
        if self.meta.exists():
            saved = json.loads(self.meta.read_text(encoding="utf-8"))
            changed = [field for field in FIXED if saved.get(field) != meta.get(field)]
            if changed:
                raise ExperimentError(
                    f"{self.meta.name}: {', '.join(changed)} changed since the run started. "
                    "Give the experiment a new name, or delete the run's files to start again."
                )
            commits = saved.get("git_shas", [])
        else:
            saved, commits = dict(meta), []
        if git_sha and git_sha not in commits:
            commits.append(git_sha)
        saved["git_shas"] = commits
        self.meta.write_text(
            json.dumps(saved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )

    def drop_errors(self) -> int:
        """Removes the errors, so that their questions are asked again. Returns how many."""
        records = self.records()
        kept = [record for record in records if not record.get("error")]
        if len(kept) < len(records):
            self.answers.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept),
                encoding="utf-8",
                newline="\n",
            )
        return len(records) - len(kept)

    def add(self, record: Mapping[str, Any]) -> None:
        with self.answers.open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
            file.flush()


def model_digest(config: Any) -> str | None:
    """Ollama's digest of the model files: the same name can point to other weights later."""
    if config.provider != "openai_compatible" or not config.base_url:
        return None
    root = config.base_url.rstrip("/").removesuffix("/v1")
    try:
        models = httpx2.get(f"{root}/api/tags", timeout=10).json().get("models", [])
    except (httpx2.HTTPError, ValueError):
        return None  # not Ollama
    names = {config.model, f"{config.model}:latest"}
    return next((m.get("digest") for m in models if m.get("name") in names), None)


def error_record(
    question_id: str, question_type: str, error: BaseException, seconds: float
) -> dict[str, Any]:
    return {
        "id": question_id,
        "type": question_type,
        "found": False,
        "text": "",
        "retrieved": None,
        "grounded": False if question_type != "unanswerable" else None,
        "citations": [],
        "seconds": round(seconds, 2),
        "error": f"{type(error).__name__}: {error}",
    }


def _cell(value: Share | None) -> str:
    if value is None:
        return ""
    return f"{value.value * 100:.0f} ({value.low * 100:.0f}-{value.high * 100:.0f})"


SUMMARY_HEADER = (
    "| Run | Done | Supported | Correct | Grounded | Abstained | Errors | Median s |\n"
    "|---|---:|---:|---:|---:|---:|---:|---:|"
)


def summary_row(
    key: str, records: Sequence[Mapping[str, Any]], dataset: Dataset, total: int
) -> str:
    scored = score_report({"questions": list(records)}, dataset)
    errors = sum(1 for record in records if record.get("error"))
    seconds = [record["seconds"] for record in records if not record.get("error")]
    return (
        f"| {key} | {len(records)}/{total} | {_cell(share(values(scored, 'supported')))} | "
        f"{_cell(share(values(scored, 'correct')))} | {_cell(share(values(scored, 'grounded')))} | "
        f"{_cell(share(values(scored, 'abstained')))} | {errors} | "
        f"{median(seconds) if seconds else 0:.1f} |"
    )


def summary(config: ExperimentConfig, rows: Iterable[str], dataset: Dataset) -> str:
    return (
        f"# Experiment {config.name}\n\n{config.description}\n\n"
        f"Dataset {dataset.name} v{dataset.version}. Percentages with their 95% bootstrap "
        "interval; errors count as wrong. Compare two runs with `dataset compare`.\n\n"
        f"{SUMMARY_HEADER}\n" + "\n".join(rows) + "\n"
    )
