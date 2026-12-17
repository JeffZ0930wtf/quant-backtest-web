"""Local contracts for editable drafts and an optional, read-only strategy review.

Implementations are supplied by the caller. No provider, network client, save or
execution step is attached to either interface.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Mapping, Protocol


@dataclass(frozen=True)
class SourceDraft:
    kind: Literal["strategy", "block"]
    name: str  # Strategy key or dotted block name, never a server filesystem path.
    source: str


@dataclass(frozen=True)
class DraftRequest:
    goal: str
    current: SourceDraft
    components: tuple[SourceDraft, ...] = ()


class DraftAssistant(Protocol):
    async def propose(self, request: DraftRequest) -> SourceDraft:
        """Suggest editable source for the same target, without saving it."""
        ...


@dataclass(frozen=True)
class ReviewRequest:
    strategy: SourceDraft
    components: tuple[SourceDraft, ...]
    parameters: Mapping[str, object] = field(default_factory=dict)
    execution_assumptions: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ReviewFinding:
    kind: Literal["risk", "conflict"]
    locations: tuple[str, ...]  # Component and function names relevant to this finding.
    trigger: str
    impact: str
    current_rule: str | None  # None indicates no clear rule in the assembled strategy.
    suggested_rule: str
    confirmation_question: str | None = None


class StrategyReviewer(Protocol):
    async def review(self, request: ReviewRequest) -> tuple[ReviewFinding, ...]:
        """Return findings only. The researcher decides which rules to adopt."""
        ...
