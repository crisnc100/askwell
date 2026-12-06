"""A stand-in for the live model in workspace tests: it answers each question with an
intent chosen by the test and keeps every request it was sent. It reports `live` mode,
because a workspace answers only with a live model."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from askwell.config import Settings
from askwell.core.intent import Intent
from askwell.llm.budget import BudgetGuard
from askwell.llm.errors import ParseError
from askwell.llm.types import ChatMessage, LLMResult, RawResponse
from askwell.pipeline.service import AskService

UNANSWERABLE = {"intent_type": "unanswerable", "unanswerable_reason": "not in the data"}

Answer = dict[str, Any] | str
AnswerSpec = Answer | tuple[Answer, Answer]


class FakeModel:
    mode = "live"
    guard = None

    def __init__(
        self, answers: Mapping[str, AnswerSpec] | Callable[[str], Answer] | None = None
    ) -> None:
        self.answers: Mapping[str, AnswerSpec] | Callable[[str], Answer] = answers or {}
        self.calls: list[list[ChatMessage]] = []
        self._lock = threading.Lock()

    def complete(
        self, *, messages: list[ChatMessage], fill: int = 1, **_: Any
    ) -> LLMResult[Intent]:
        with self._lock:
            self.calls.append(messages)
        question = next(m.content for m in messages if m.role == "user")
        if callable(self.answers):
            answer: Answer = self.answers(question)
        else:
            spec = self.answers.get(question, UNANSWERABLE)
            answer = spec[fill - 1] if isinstance(spec, tuple) else spec
        content = answer if isinstance(answer, str) else json.dumps(answer)
        raw = RawResponse(content=content, parsed=None, usage={}, model="test/fake")
        try:
            value = Intent.model_validate_json(content)
        except ValueError as exc:
            raise ParseError("not an intent", content) from exc
        return LLMResult[Intent](
            value=value, raw=raw, cost_usd=0.0, cost_source="replay", replayed=False, key="fake"
        )

    @contextmanager
    def reserve_ask(self, guard: BudgetGuard) -> Iterator[None]:
        """The real gateway holds the ask's whole budget against the daily cap; this one
        has no cap."""
        yield

    @property
    def system_prompts(self) -> list[str]:
        return [call[0].content for call in self.calls]


def fake_service(settings: Settings, model: FakeModel) -> AskService:
    return AskService(settings, {}, model, None, model="test/fake")  # type: ignore[arg-type]
