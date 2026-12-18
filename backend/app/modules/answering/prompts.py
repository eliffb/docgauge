"""Prompts are files with a version in their name. A published version never changes."""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from string import Template

PROMPTS = Path(__file__).parent / "prompts"
CURRENT = "answer-v2"


@dataclass(frozen=True)
class Prompt:
    version: str
    sha256: str  # of the file, stored with each answer: proves which text the model got
    system: str
    user: Template  # $sources and $question

    def render(self, *, sources: str, question: str) -> tuple[str, str]:
        return self.system, self.user.substitute(sources=sources, question=question)


def load_prompt(version: str | None = None) -> Prompt:
    version = version or CURRENT
    # Line endings normalized: a checkout on Windows must give the same hash.
    text = (PROMPTS / f"{version}.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
    _, rest = text.split("=== system ===\n", 1)
    system, user = rest.split("=== user ===\n", 1)
    return Prompt(
        version=version,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        system=system.strip(),
        user=Template(user.strip()),
    )
