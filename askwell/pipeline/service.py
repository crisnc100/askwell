"""The ask service: schemas, the model gateway, the graph, the executor and the audit."""

from __future__ import annotations

import json
import logging
import os
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Engine, create_engine

from askwell.bench.compare import normalize_cell
from askwell.config import Settings
from askwell.core import hiding, intent_v4
from askwell.core.audit import AuditEntry, AuditLog, AuditSink, params_hash
from askwell.core.executor import ExecutionError, Executor, readonly_engine
from askwell.core.features import SECOND_PASS_SLOTS
from askwell.core.intent import Intent
from askwell.core.registry import Registry, load_registry
from askwell.core.validate import QueryPlan, ValidationResult, validate
from askwell.llm.budget import BudgetGuard
from askwell.llm.daily import DailySpend
from askwell.llm.errors import ReplayMissError
from askwell.llm.gateway import Gateway
from askwell.llm.pricing import PriceBook
from askwell.llm.providers import ProviderRouter
from askwell.llm.replay import ReplayStore
from askwell.llm.simulate import PendingRequestError, register_response_model
from askwell.llm.types import ChatMessage, LLMResult
from askwell.pipeline.describe import describe_intent
from askwell.pipeline.graph import AskState, build_fill_graph, build_graph
from askwell.pipeline.prompt import (
    PROMPT_VERSION,
    SECOND_PROMPT_VERSION,
    PromptView,
    first_messages,
    registry_view,
    second_messages,
)

log = logging.getLogger("askwell.ask")
# What an ask says when its query fails. The driver's message is left out of the answer:
# a database error can quote a stored value, or name the database's host and port.
QUERY_FAILED = "the query failed"


class SecondPassIntent(Intent):
    """The full form under its own name: the second pass's requests, recordings and
    exported answers never share a schema name with the first pass's."""


register_response_model(intent_v4.Intent)
register_response_model(SecondPassIntent)

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_FILE = ROOT / "config" / "schemas.yaml"
RECORDINGS_FILE = "interpret.jsonl"
CLARIFICATION_PROMPT = "Which did you mean?"


class UnknownSchemaError(KeyError):
    pass


@dataclass(frozen=True)
class AskTarget:
    """Everything one ask runs against. A configured schema and an uploaded workspace
    both become one of these, so they share the whole pipeline.

    `now` is the reference time relative dates resolve against: the pinned
    `ASKWELL_NOW` for configured schemas (so evals reproduce), or the wall clock in
    the workspace's time zone, as a naive local time, for a workspace. `time_zone` is
    the label the prompt gives that time."""

    schema_id: str
    registry: Registry
    engine: Engine
    allow_draft: bool
    now: datetime
    time_zone: str
    audit: AuditSink | None


@dataclass(frozen=True)
class SchemaConfig:
    id: str
    title: str
    registry_path: Path
    db_url: str
    allow_draft: bool = False
    examples: list[str] = field(default_factory=list[str])


def load_schemas(settings: Settings, path: Path = SCHEMAS_FILE) -> dict[str, SchemaConfig]:
    """`config/schemas.yaml`: schema id -> registry path, DB URL env var, examples.

    `db_url_env` names an environment variable; ASKWELL_* variables fall back to the
    matching setting (so the default compose URLs work without a .env)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, SchemaConfig] = {}
    for schema_id, entry in (data.get("schemas") or {}).items():
        env = str(entry["db_url_env"])
        url = os.environ.get(env)
        if url is None and env.startswith("ASKWELL_"):
            url = getattr(settings, env.removeprefix("ASKWELL_").lower(), None)
        if url is None:
            raise ValueError(f"schema {schema_id}: {env} is not set")
        registry_path = Path(entry["registry"])
        out[schema_id] = SchemaConfig(
            id=schema_id,
            title=str(entry.get("title", schema_id)),
            registry_path=registry_path if registry_path.is_absolute() else ROOT / registry_path,
            db_url=str(url),
            allow_draft=bool(entry.get("allow_draft", False)),
            examples=[str(q) for q in entry.get("examples") or []],
        )
    return out


def daily_spend(settings: Settings) -> DailySpend | None:
    """The global daily cap, when one is configured. Every live gateway shares it."""
    if settings.daily_spend_cap_usd is None:
        return None
    return DailySpend(ROOT / settings.spend_db, settings.daily_spend_cap_usd)


def build_gateway(
    settings: Settings,
    mode: str | None = None,
    *,
    store_path: Path | None = None,
    pending_dir: Path | None = None,
    budget_usd: float | None = None,
) -> Gateway:
    """A gateway for `mode`. The eval passes its own store and pending directory so each
    schema and system keeps separate recordings."""
    chosen = mode or settings.llm_mode
    store = ReplayStore(store_path or ROOT / settings.replay_dir / RECORDINGS_FILE)
    if chosen in ("replay", "export"):
        return Gateway(
            mode=chosen,  # type: ignore[arg-type]
            store=store,
            transport=None,
            price_lookup=lambda _m: None,
            guard=None,
            max_tokens=settings.max_tokens,
            pending_dir=pending_dir or ROOT / settings.pending_dir,
        )
    router = ProviderRouter(
        settings, load_openrouter_prices=lambda: PriceBook.fetch(settings.openrouter_base_url)
    )
    return Gateway(
        mode=chosen,  # type: ignore[arg-type]
        store=store,
        transport=router,
        price_lookup=router.price,
        guard=BudgetGuard(budget_usd if budget_usd is not None else settings.ask_budget_usd),
        max_tokens=settings.max_tokens,
        daily=daily_spend(settings),
        live_answers_off=settings.live_answers_off,
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def _compare_in_order(plan1: QueryPlan, plan2: QueryPlan) -> bool:
    return bool(plan1.order_by and plan2.order_by) or "date_series" in (
        plan1.intent_type,
        plan2.intent_type,
    )


def rows_agree(
    rows_a: Sequence[Sequence[Any]],
    rows_b: Sequence[Sequence[Any]],
    *,
    ordered: bool,
    row_cap: int,
    columns: tuple[Sequence[str], Sequence[str]] | None = None,
) -> bool:
    """Two results agree only when they have the same column count and the same normalized
    rows (in order for ordered plans, as a multiset otherwise). Exact normalized equality
    with no column-permutation search keeps worst-case work O(n log n) in the rows.

    `columns`, the two results' column names, makes the count hold for empty results
    too. Only the count is compared: two fills that name the same value differently
    (an alias) still agree."""
    if columns is not None and len(columns[0]) != len(columns[1]):
        return False
    a = rows_a[:row_cap]
    b = rows_b[:row_cap]
    if len(a) != len(b):
        return False
    if not a:
        return True
    width = len(a[0])
    if len(b[0]) != width:
        return False
    norm_a = [tuple(_agree_cell(v) for v in row) for row in a]
    norm_b = [tuple(_agree_cell(v) for v in row) for row in b]
    if ordered:
        return norm_a == norm_b
    return sorted(norm_a) == sorted(norm_b)


def _agree_cell(value: Any) -> Any:
    """A cell as two fills are compared: the scorer's normal form, except that an
    integer stays exact. As a float, two integers past 2**53 would read as equal."""
    if isinstance(value, int) and not isinstance(value, bool):
        return ("num", value)
    return normalize_cell(value)


@dataclass
class ClarificationOption:
    description: str
    intent: dict[str, Any]
    validation: dict[str, Any]
    sql: str
    params: dict[str, Any]
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    tied_at_cutoff: bool = False
    tied_within_group: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "intent": self.intent,
            "validation": self.validation,
            "sql": self.sql,
            "params": {k: _jsonable(v) for k, v in self.params.items()},
            "columns": self.columns,
            "rows": [[_jsonable(v) for v in row] for row in self.rows],
            "truncated": self.truncated,
            "tied_at_cutoff": self.tied_at_cutoff,
            "tied_within_group": self.tied_within_group,
        }


@dataclass
class Clarification:
    prompt: str
    options: list[ClarificationOption]

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "options": [opt.to_dict() for opt in self.options],
        }


@dataclass
class AskResult:
    trace_id: str
    schema_id: str
    question: str
    intent: dict[str, Any] | None
    validation: dict[str, Any]
    sql: str | None
    params: dict[str, Any] | None
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    refusal: str | None
    cost_usd: float
    model: str
    provenance: dict[str, str] | None
    prompt_truncation: list[str]
    tied_at_cutoff: bool = False
    tied_within_group: bool = False
    clarification: Clarification | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "trace_id": self.trace_id,
            "schema_id": self.schema_id,
            "question": self.question,
            "intent": self.intent,
            "validation": self.validation,
            "sql": self.sql,
            "params": {k: _jsonable(v) for k, v in (self.params or {}).items()}
            if self.params is not None
            else None,
            "columns": self.columns,
            "rows": [[_jsonable(v) for v in row] for row in self.rows],
            "truncated": self.truncated,
            "tied_at_cutoff": self.tied_at_cutoff,
            "tied_within_group": self.tied_within_group,
            "refusal": self.refusal,
            "clarification": self.clarification.to_dict() if self.clarification else None,
            "cost_usd": self.cost_usd,
            "model": self.model,
            "provenance": self.provenance,
            "prompt_truncation": self.prompt_truncation,
        }


class AskService:
    def __init__(
        self,
        settings: Settings,
        schemas: dict[str, SchemaConfig],
        gateway: Gateway,
        audit: AuditLog | None,
        model: str | None = None,
    ) -> None:
        chosen = model or settings.default_model
        if chosen is None:
            raise ValueError("no model configured (ASKWELL_DEFAULT_MODEL)")
        self.settings = settings
        self.schemas = schemas
        self.gateway = gateway
        self.audit = audit
        self.model = chosen
        # The API gives each ask its own budget; an eval run shares one guard instead.
        self.reset_budget_per_ask = True
        self._registries: dict[str, Registry] = {}
        self._engines: dict[str, Engine] = {}

    @classmethod
    def from_settings(cls, settings: Settings, mode: str | None = None) -> AskService:
        audit = AuditLog(create_engine(settings.app_database_url))
        return cls(settings, load_schemas(settings), build_gateway(settings, mode), audit)

    def registry(self, schema_id: str) -> Registry:
        if schema_id not in self.schemas:
            raise UnknownSchemaError(schema_id)
        if schema_id not in self._registries:
            self._registries[schema_id] = load_registry(self.schemas[schema_id].registry_path)
        return self._registries[schema_id]

    def engine(self, schema_id: str) -> Engine:
        if schema_id not in self._engines:
            self._engines[schema_id] = readonly_engine(self.schemas[schema_id].db_url)
        return self._engines[schema_id]

    def use_engine(self, schema_id: str, engine: Engine) -> None:
        """Share an engine the caller already opened (the eval reuses one per schema)."""
        self._engines[schema_id] = engine

    def close(self) -> None:
        for engine in self._engines.values():
            engine.dispose()
        self._engines.clear()

    def record_pick(self, trace_id: str, choice: int) -> bool:
        """Record which clarification reading the user picked in the app audit log."""
        if self.audit is None:
            return False
        return self.audit.record_pick(trace_id, choice)

    def ask(
        self,
        schema_id: str,
        question: str,
        *,
        trial: int = 1,
        context: dict[str, Any] | None = None,
        hidden: Sequence[str] = (),
    ) -> AskResult:
        """Answer one question. `trial` > 1 asks again as an independent sample: it is
        part of the prompt version, so it gets its own recording. `hidden` names tables
        and fields the asker switched off (askwell/core/hiding.py); the ask runs against
        a registry without them, and its audit row lists them. The API calls
        `check_hidden` first, so a bad list is refused before any audit row is written.

        This is the one place that guarantees every ask exactly one audit row. The paths
        inside (answered, refused, query error, budget stop) write their own row; any
        failure that leaves before one was written (a missing registry or database, a
        gateway or recording error) gets an error row here, then is re-raised so the
        API status and CLI exit code stay the same."""
        if not hidden:
            return self._audited(
                schema_id, self.audit, lambda: self.target(schema_id), question, trial, context
            )
        names = list(hidden)
        audit = _WithHidden(self.audit, names) if self.audit is not None else None

        def build() -> AskTarget:
            full = self.target(schema_id)
            hiding.check(full.registry, names)
            return replace(full, registry=hiding.reduce(full.registry, names), audit=audit)

        return self._audited(schema_id, audit, build, question, trial, context)

    def check_hidden(self, schema_id: str, hidden: Sequence[str]) -> None:
        """Raises hiding.HiddenNameError unless every name may be switched off in this
        schema."""
        hiding.check(self.registry(schema_id), hidden)

    def target(self, schema_id: str) -> AskTarget:
        """The ask target for a schema in `config/schemas.yaml`."""
        registry = self.registry(schema_id)
        return AskTarget(
            schema_id=schema_id,
            registry=registry,
            engine=self.engine(schema_id),
            allow_draft=self.schemas[schema_id].allow_draft,
            now=self.settings.now,
            time_zone="UTC",
            audit=self.audit,
        )

    def ask_target(
        self,
        target: AskTarget,
        question: str,
        *,
        trial: int = 1,
        context: dict[str, Any] | None = None,
    ) -> AskResult:
        """`ask`, for a target the caller built (an uploaded workspace)."""
        return self._audited(
            target.schema_id, target.audit, lambda: target, question, trial, context
        )

    def _audited(
        self,
        schema_id: str,
        audit_log: AuditSink | None,
        build: Callable[[], AskTarget],
        question: str,
        trial: int,
        context: dict[str, Any] | None,
    ) -> AskResult:
        trace_id = str(uuid.uuid4())
        audit = _OneRow(audit_log)
        # A fresh guard per ask, held here rather than on the shared gateway, so
        # concurrent requests never reset or charge each other's budget. (The eval turns
        # this off and shares one run-wide guard through gateway.guard.) The guard is
        # charged when a call is paid for, so its total is the ask's spend even when a
        # later step fails.
        ask_guard = (
            BudgetGuard(self.settings.ask_budget_usd)
            if self.gateway.mode in ("live", "record") and self.reset_budget_per_ask
            else None
        )
        try:
            if ask_guard is None:
                return self._ask(build(), question, trace_id, audit, ask_guard, trial, context)
            with self.gateway.reserve_ask(ask_guard):
                return self._ask(build(), question, trace_id, audit, ask_guard, trial, context)
        except Exception as exc:
            if not audit.written:
                spent = ask_guard.spent_usd if ask_guard is not None else 0.0
                try:
                    self._audit_failure(audit, schema_id, question, trace_id, exc, spent)
                except Exception:
                    # Never let a broken audit database hide the error that matters.
                    log.exception("could not write the audit row for ask %s", trace_id)
            raise

    def _ask(
        self,
        target: AskTarget,
        question: str,
        trace_id: str,
        audit: _OneRow,
        ask_guard: BudgetGuard | None,
        trial: int,
        context: dict[str, Any] | None,
    ) -> AskResult:
        schema_id = target.schema_id
        registry = target.registry
        view = registry_view(
            registry,
            target.now,
            self.settings.prompt_budget_chars,
            target.time_zone,
            self.settings.features,
        )
        for step in view.truncation:
            log.info("prompt truncation for %s: %s", schema_id, step)
        prompt_version = PROMPT_VERSION if trial == 1 else f"{PROMPT_VERSION}+trial{trial}"
        request_context = {"schema_id": schema_id, "question": question, **(context or {})}

        check = self._validator(target, second_pass=False)

        if "agree" in self.settings.features:
            return self._ask_agree(
                target,
                question,
                trace_id,
                audit,
                ask_guard,
                view,
                prompt_version,
                request_context,
                check,
                trial,
            )

        def interpret(messages: list[ChatMessage]) -> LLMResult[Intent]:
            return _as_form(
                self.gateway.complete(
                    guard=ask_guard,
                    model=self.model,
                    prompt_version=prompt_version,
                    messages=messages,
                    schema=intent_v4.Intent,
                    context=request_context,
                )
            )

        execute = self._executor(target, question, trace_id, audit)
        graph = build_graph(interpret, check, execute, refuse_on_budget=self.reset_budget_per_ask)
        state: AskState = graph.invoke(
            {"question": question, "messages": first_messages(view, question), "attempts": []}
        )
        if not self._wants_second_pass(state):
            return self._result(audit, schema_id, question, trace_id, state, view.truncation)
        answered, second, total = self._second_pass(
            target,
            question,
            trace_id,
            audit,
            ask_guard,
            view,
            trial,
            request_context,
            _validation(state),
            state.get("cost_usd", 0.0),
        )
        if answered is not None:
            return answered
        # The second pass did not answer: the first pass's reason stands, with both
        # passes' spend.
        state = {**state, "cost_usd": total}
        return self._result(
            audit, schema_id, question, trace_id, state, view.truncation, {"second_pass": second}
        )

    def _executor(
        self,
        target: AskTarget,
        question: str,
        trace_id: str,
        audit: _OneRow,
        extra: dict[str, Any] | None = None,
    ) -> Callable[[QueryPlan, AskState], Any]:
        """Runs a validated plan and audits it; `extra` joins the audited validation."""
        executor = Executor(
            target.engine,
            audit=audit if audit.enabled else None,
            timeout_s=self.settings.query_timeout_s,
            row_cap=self.settings.row_cap,
        )

        def execute(plan: QueryPlan, state: AskState) -> Any:
            return executor.execute(
                plan,
                question=question,
                intent_json=_intent_json(state),
                validation_json=json.dumps({**_validation(state), **(extra or {})}),
                schema_id=target.schema_id,
                cost_usd=state.get("cost_usd", 0.0),
                model=self.model,
                trace_id=trace_id,
            )

        return execute

    def _wants_second_pass(self, state: AskState) -> bool:
        """Only a first pass that ended without a valid intent: a refusal, or no valid
        intent after its retry. A budget stop ends the ask, and a query that failed had
        a valid intent."""
        return (
            "second_pass" in self.settings.features
            and state.get("plan") is None
            and not state.get("budget_stopped")
        )

    def _validator(
        self, target: AskTarget, *, second_pass: bool
    ) -> Callable[[Intent], ValidationResult]:
        features = self.settings.features
        if not second_pass:
            features = features - SECOND_PASS_SLOTS
        return partial(
            validate,
            registry=target.registry,
            now=target.now,
            allow_draft=target.allow_draft,
            row_cap=self.settings.row_cap,
            features=features,
        )

    def _second_pass(
        self,
        target: AskTarget,
        question: str,
        trace_id: str,
        audit: _OneRow,
        ask_guard: BudgetGuard | None,
        view: PromptView,
        trial: int,
        request_context: dict[str, Any],
        first_validation: dict[str, Any],
        first_cost: float,
    ) -> tuple[AskResult | None, dict[str, Any], float]:
        """One more interpret with the full form, its own retry, the same budget and kill
        switch. Returns the result when it found a valid intent (answered, or the query
        failed), the second pass's validation, and the ask's whole spend. With
        `second_agree` it fills twice and answers only when both fills return the same
        rows."""
        check = self._validator(target, second_pass=True)
        version = SECOND_PROMPT_VERSION if trial == 1 else f"{SECOND_PROMPT_VERSION}+trial{trial}"

        def interpret_fill(fill: int) -> Callable[[list[ChatMessage]], LLMResult[Intent]]:
            context = {**request_context, "pass": "second", "fill": fill}

            def interpret(messages: list[ChatMessage]) -> LLMResult[Intent]:
                return _as_form(
                    self.gateway.complete(
                        guard=ask_guard,
                        model=self.model,
                        prompt_version=version,
                        messages=messages,
                        schema=SecondPassIntent,
                        context=context,
                        max_tokens=self.settings.second_pass_max_tokens,
                        fill=fill,
                    )
                )

            return interpret

        extra = {"first_pass": first_validation}
        start: AskState = {
            "question": question,
            "messages": second_messages(view, question),
            "attempts": [],
        }
        if "second_agree" in self.settings.features:
            return self._second_agree(
                target,
                question,
                trace_id,
                audit,
                view,
                check,
                interpret_fill,
                start,
                extra,
                first_cost,
            )
        execute = self._executor(target, question, trace_id, audit, extra)
        graph = build_graph(
            interpret_fill(1), check, execute, refuse_on_budget=self.reset_budget_per_ask
        )
        state: AskState = graph.invoke({**start, "cost_usd": first_cost})
        total = state.get("cost_usd", 0.0)
        if state.get("plan") is None:
            return None, _validation(state), total
        result = self._result(
            audit,
            target.schema_id,
            question,
            trace_id,
            state,
            view.truncation,
            extra,
        )
        return result, _validation(state), total

    def _second_agree_failed(
        self,
        target: AskTarget,
        question: str,
        trace_id: str,
        audit: _OneRow,
        view: PromptView,
        state1: AskState,
        state2: AskState,
        validation: dict[str, Any],
        extra: dict[str, Any],
        total: float,
    ) -> AskResult:
        """Both fills were valid but a query failed: the ask ends as a failed query does
        after a one-fill second pass, with "the query failed" and an error audit row."""
        failed = {**validation, "error": QUERY_FAILED, **extra}
        intent = state1.get("intent")
        assert intent is not None
        audit.record(
            AuditEntry(
                trace_id=trace_id,
                schema_id=target.schema_id,
                question=question,
                intent=_intent_json(state1),
                validation=json.dumps(failed),
                sql=None,
                params_hash=None,
                row_count=None,
                cost_usd=total,
                model=self.model,
                outcome="error",
            )
        )
        return AskResult(
            trace_id=trace_id,
            schema_id=target.schema_id,
            question=question,
            intent=intent.model_dump(mode="json", exclude_defaults=True),
            validation=failed,
            sql=None,
            params=None,
            columns=[],
            rows=[],
            truncated=False,
            refusal=QUERY_FAILED,
            cost_usd=total,
            model=self.model,
            provenance=state1.get("provenance") or state2.get("provenance"),
            prompt_truncation=view.truncation,
        )

    def _second_agree(
        self,
        target: AskTarget,
        question: str,
        trace_id: str,
        audit: _OneRow,
        view: PromptView,
        check: Callable[[Intent], ValidationResult],
        interpret_fill: Callable[[int], Callable[[list[ChatMessage]], LLMResult[Intent]]],
        start: AskState,
        extra: dict[str, Any],
        first_cost: float,
    ) -> tuple[AskResult | None, dict[str, Any], float]:
        """Two second-pass fills in parallel. Askwell answers only when both validate and
        their rows are exactly equal; a failed query ends the ask as "the query failed";
        anything else (a refusal, an invalid fill, a budget stop, different rows) leaves
        the first pass's reason standing. Nothing here asks the user to choose."""

        def run_fill(fill: int) -> AskState:
            graph = build_fill_graph(
                interpret_fill(fill), check, refuse_on_budget=self.reset_budget_per_ask
            )
            result: AskState = graph.invoke(dict(start))
            return result

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run_fill, 1), pool.submit(run_fill, 2)]
            errors: list[BaseException] = []
            states: list[AskState] = []
            for future in futures:
                try:
                    states.append(future.result())
                except BaseException as exc:
                    errors.append(exc)
        if errors:
            raise errors[0]
        state1, state2 = states
        total = first_cost + state1.get("cost_usd", 0.0) + state2.get("cost_usd", 0.0)
        validation: dict[str, Any] = {
            "ok": False,
            "attempts": [*state1.get("attempts", []), *state2.get("attempts", [])],
            "fills": [_validation(state1), _validation(state2)],
        }
        stopped = state1.get("refusal") if state1.get("budget_stopped") else None
        stopped = stopped or (state2.get("refusal") if state2.get("budget_stopped") else None)
        if stopped is not None:
            validation["stopped"] = stopped
        plan1, plan2 = state1.get("plan"), state2.get("plan")
        if plan1 is None or plan2 is None:
            return None, validation, total
        runner = Executor(
            target.engine,
            audit=None,
            timeout_s=self.settings.query_timeout_s,
            row_cap=self.settings.row_cap,
        )
        try:
            exec1 = runner.execute(plan1, trace_id=trace_id)
            exec2 = exec1 if plan1 == plan2 else runner.execute(plan2, trace_id=trace_id)
        except ExecutionError as exc:
            _log_failed_query(trace_id, exc)
            return (
                self._second_agree_failed(
                    target,
                    question,
                    trace_id,
                    audit,
                    view,
                    state1,
                    state2,
                    validation,
                    extra,
                    total,
                ),
                validation,
                total,
            )
        if not rows_agree(
            exec1.result.rows,
            exec2.result.rows,
            ordered=_compare_in_order(plan1, plan2),
            row_cap=self.settings.row_cap,
            columns=(exec1.result.columns, exec2.result.columns),
        ):
            validation["disagreed"] = True
            return None, validation, total
        answered = {**validation, "ok": True, **extra}
        intent = state1.get("intent")
        assert intent is not None
        audit.record(
            AuditEntry(
                trace_id=trace_id,
                schema_id=target.schema_id,
                question=question,
                intent=_intent_json(state1),
                validation=json.dumps(answered),
                sql=exec1.sql,
                params_hash=params_hash(exec1.params),
                row_count=exec1.result.row_count,
                cost_usd=total,
                model=self.model,
                outcome="answered",
            )
        )
        result = AskResult(
            trace_id=trace_id,
            schema_id=target.schema_id,
            question=question,
            intent=intent.model_dump(mode="json", exclude_defaults=True),
            validation=answered,
            sql=exec1.sql,
            params=exec1.params,
            columns=exec1.result.columns,
            rows=[list(r) for r in exec1.result.rows],
            truncated=exec1.result.truncated,
            refusal=None,
            cost_usd=total,
            model=self.model,
            provenance=state1.get("provenance") or state2.get("provenance"),
            prompt_truncation=view.truncation,
            tied_at_cutoff=exec1.tied_at_cutoff,
            tied_within_group=exec1.tied_within_group,
        )
        return result, validation, total

    def _ask_agree(
        self,
        target: AskTarget,
        question: str,
        trace_id: str,
        audit: _OneRow,
        ask_guard: BudgetGuard | None,
        view: PromptView,
        prompt_version: str,
        request_context: dict[str, Any],
        check: Callable[[Intent], ValidationResult],
        trial: int,
    ) -> AskResult:
        schema_id = target.schema_id

        def run_fill(fill: int) -> AskState:
            fill_context = {**request_context, "fill": fill}

            def interpret(messages: list[ChatMessage]) -> LLMResult[Intent]:
                return _as_form(
                    self.gateway.complete(
                        guard=ask_guard,
                        model=self.model,
                        prompt_version=prompt_version,
                        messages=messages,
                        schema=intent_v4.Intent,
                        context=fill_context,
                        fill=fill,
                    )
                )

            graph = build_fill_graph(interpret, check, refuse_on_budget=self.reset_budget_per_ask)
            result: AskState = graph.invoke(
                {"question": question, "messages": first_messages(view, question), "attempts": []}
            )
            return result

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(run_fill, 1)
            f2 = pool.submit(run_fill, 2)
            err1: BaseException | None = None
            err2: BaseException | None = None
            state1: AskState | None = None
            state2: AskState | None = None
            try:
                state1 = f1.result()
            except BaseException as exc:
                err1 = exc
            try:
                state2 = f2.result()
            except BaseException as exc:
                err2 = exc
        if err1 is not None:
            raise err1
        if err2 is not None:
            raise err2
        assert state1 is not None
        assert state2 is not None

        total_cost = state1.get("cost_usd", 0.0) + state2.get("cost_usd", 0.0)
        provenance = state1.get("provenance") or state2.get("provenance")
        plan1 = state1.get("plan")
        plan2 = state2.get("plan")

        if plan1 is None or plan2 is None:
            chosen = state1 if plan1 is None else state2
            other = state2 if plan1 is None else state1
            # Keep the refusing fill's attempts last so refusal explainers inspect its errors.
            attempts = [*other.get("attempts", []), *chosen.get("attempts", [])]
            refusal = chosen.get("refusal")
            validation: dict[str, Any] = {
                "ok": False,
                "attempts": attempts,
                "fills": [_validation(state1), _validation(state2)],
            }
            stopped = bool(state1.get("budget_stopped") or state2.get("budget_stopped"))
            if chosen.get("budget_stopped"):
                validation["stopped"] = refusal
            elif "second_pass" in self.settings.features and not stopped:
                answered, second, total_cost = self._second_pass(
                    target,
                    question,
                    trace_id,
                    audit,
                    ask_guard,
                    view,
                    trial,
                    request_context,
                    validation,
                    total_cost,
                )
                if answered is not None:
                    return answered
                validation["second_pass"] = second
            audit.record(
                AuditEntry(
                    trace_id=trace_id,
                    schema_id=schema_id,
                    question=question,
                    intent=_intent_json(chosen),
                    validation=json.dumps(validation),
                    sql=None,
                    params_hash=None,
                    row_count=None,
                    cost_usd=total_cost,
                    model=self.model,
                    outcome="refused",
                )
            )
            intent = chosen.get("intent")
            return AskResult(
                trace_id=trace_id,
                schema_id=schema_id,
                question=question,
                intent=intent.model_dump(mode="json", exclude_defaults=True) if intent else None,
                validation=validation,
                sql=None,
                params=None,
                columns=[],
                rows=[],
                truncated=False,
                refusal=refusal,
                cost_usd=total_cost,
                model=self.model,
                provenance=provenance,
                prompt_truncation=view.truncation,
            )

        all_attempts = [*state1.get("attempts", []), *state2.get("attempts", [])]
        validation = {
            "ok": True,
            "attempts": all_attempts,
            "fills": [_validation(state1), _validation(state2)],
        }
        intent1 = state1.get("intent")
        intent2 = state2.get("intent")
        assert intent1 is not None
        assert intent2 is not None
        intent1_dict = intent1.model_dump(mode="json", exclude_defaults=True)
        intent2_dict = intent2.model_dump(mode="json", exclude_defaults=True)

        if plan1 == plan2:
            executor = Executor(
                target.engine,
                audit=audit if audit.enabled else None,
                timeout_s=self.settings.query_timeout_s,
                row_cap=self.settings.row_cap,
            )
            try:
                exec1 = executor.execute(
                    plan1,
                    question=question,
                    intent_json=_intent_json(state1),
                    validation_json=json.dumps(validation),
                    schema_id=schema_id,
                    cost_usd=total_cost,
                    model=self.model,
                    trace_id=trace_id,
                )
            except ExecutionError as exc:
                _log_failed_query(trace_id, exc)
                return AskResult(
                    trace_id=trace_id,
                    schema_id=schema_id,
                    question=question,
                    intent=intent1_dict,
                    validation=validation,
                    sql=None,
                    params=None,
                    columns=[],
                    rows=[],
                    truncated=False,
                    refusal=QUERY_FAILED,
                    cost_usd=total_cost,
                    model=self.model,
                    provenance=provenance,
                    prompt_truncation=view.truncation,
                )
            return AskResult(
                trace_id=trace_id,
                schema_id=schema_id,
                question=question,
                intent=intent1_dict,
                validation=validation,
                sql=exec1.sql,
                params=exec1.params,
                columns=exec1.result.columns,
                rows=[list(r) for r in exec1.result.rows],
                truncated=exec1.result.truncated,
                refusal=None,
                cost_usd=total_cost,
                model=self.model,
                provenance=provenance,
                prompt_truncation=view.truncation,
                tied_at_cutoff=exec1.tied_at_cutoff,
                tied_within_group=exec1.tied_within_group,
            )

        runner = Executor(
            target.engine,
            audit=None,
            timeout_s=self.settings.query_timeout_s,
            row_cap=self.settings.row_cap,
        )
        try:
            exec1 = runner.execute(plan1, trace_id=trace_id)
            exec2 = runner.execute(plan2, trace_id=trace_id)
        except ExecutionError as exc:
            _log_failed_query(trace_id, exc)
            audit.record(
                AuditEntry(
                    trace_id=trace_id,
                    schema_id=schema_id,
                    question=question,
                    intent=_intent_json(state1),
                    validation=json.dumps(validation),
                    sql=None,
                    params_hash=None,
                    row_count=None,
                    cost_usd=total_cost,
                    model=self.model,
                    outcome="error",
                )
            )
            return AskResult(
                trace_id=trace_id,
                schema_id=schema_id,
                question=question,
                intent=intent1_dict,
                validation=validation,
                sql=None,
                params=None,
                columns=[],
                rows=[],
                truncated=False,
                refusal=QUERY_FAILED,
                cost_usd=total_cost,
                model=self.model,
                provenance=provenance,
                prompt_truncation=view.truncation,
            )

        if rows_agree(
            exec1.result.rows,
            exec2.result.rows,
            ordered=_compare_in_order(plan1, plan2),
            row_cap=self.settings.row_cap,
            columns=(exec1.result.columns, exec2.result.columns),
        ):
            audit.record(
                AuditEntry(
                    trace_id=trace_id,
                    schema_id=schema_id,
                    question=question,
                    intent=_intent_json(state1),
                    validation=json.dumps(validation),
                    sql=exec1.sql,
                    params_hash=params_hash(exec1.params),
                    row_count=exec1.result.row_count,
                    cost_usd=total_cost,
                    model=self.model,
                    outcome="answered",
                )
            )
            return AskResult(
                trace_id=trace_id,
                schema_id=schema_id,
                question=question,
                intent=intent1_dict,
                validation=validation,
                sql=exec1.sql,
                params=exec1.params,
                columns=exec1.result.columns,
                rows=[list(r) for r in exec1.result.rows],
                truncated=exec1.result.truncated,
                refusal=None,
                cost_usd=total_cost,
                model=self.model,
                provenance=provenance,
                prompt_truncation=view.truncation,
                tied_at_cutoff=exec1.tied_at_cutoff,
                tied_within_group=exec1.tied_within_group,
            )

        opt1 = ClarificationOption(
            description=describe_intent(intent1),
            intent=intent1_dict,
            validation=_validation(state1),
            sql=exec1.sql,
            params=exec1.params,
            columns=exec1.result.columns,
            rows=[list(r) for r in exec1.result.rows],
            truncated=exec1.result.truncated,
            tied_at_cutoff=exec1.tied_at_cutoff,
            tied_within_group=exec1.tied_within_group,
        )
        opt2 = ClarificationOption(
            description=describe_intent(intent2),
            intent=intent2_dict,
            validation=_validation(state2),
            sql=exec2.sql,
            params=exec2.params,
            columns=exec2.result.columns,
            rows=[list(r) for r in exec2.result.rows],
            truncated=exec2.result.truncated,
            tied_at_cutoff=exec2.tied_at_cutoff,
            tied_within_group=exec2.tied_within_group,
        )
        clarification = Clarification(prompt=CLARIFICATION_PROMPT, options=[opt1, opt2])
        public_validation = {**validation, "clarified": True}
        audit_validation = {
            **public_validation,
            "options": [
                {
                    "description": opt.description,
                    "intent": opt.intent,
                    "sql": opt.sql,
                    "params_hash": params_hash(opt.params),
                    "row_count": len(opt.rows),
                }
                for opt in clarification.options
            ],
        }
        audit.record(
            AuditEntry(
                trace_id=trace_id,
                schema_id=schema_id,
                question=question,
                intent=json.dumps([opt1.intent, opt2.intent]),
                validation=json.dumps(audit_validation),
                sql=None,
                params_hash=None,
                row_count=None,
                cost_usd=total_cost,
                model=self.model,
                outcome="clarified",
            )
        )
        return AskResult(
            trace_id=trace_id,
            schema_id=schema_id,
            question=question,
            intent=None,
            validation=public_validation,
            sql=None,
            params=None,
            columns=[],
            rows=[],
            truncated=False,
            refusal=None,
            cost_usd=total_cost,
            model=self.model,
            provenance=provenance,
            prompt_truncation=view.truncation,
            clarification=clarification,
        )

    def _audit_failure(
        self,
        audit: _OneRow,
        schema_id: str,
        question: str,
        trace_id: str,
        exc: Exception,
        cost_usd: float,
    ) -> None:
        reason = _failure_reason(exc)
        audit.record(
            AuditEntry(
                trace_id=trace_id,
                schema_id=schema_id,
                question=question,
                intent="null",
                validation=json.dumps({"ok": False, "error": reason}),
                sql=None,
                params_hash=None,
                row_count=None,
                cost_usd=cost_usd,
                model=self.model,
                outcome="error",
            )
        )

    def _result(
        self,
        audit: _OneRow,
        schema_id: str,
        question: str,
        trace_id: str,
        state: AskState,
        truncation: list[str],
        extra: dict[str, Any] | None = None,
    ) -> AskResult:
        """`extra` joins the validation: the other pass's, when a second pass ran."""
        execution = state.get("execution")
        refusal = state.get("refusal")
        error = state.get("execution_error")
        if error is not None:
            _log_failed_query(trace_id, error)
            refusal = QUERY_FAILED
        intent = state.get("intent")
        validation = {**_validation(state), **(extra or {})}
        if execution is None and error is None:
            # Answered and failed executions are audited by the executor; refusals here.
            audit.record(
                AuditEntry(
                    trace_id=trace_id,
                    schema_id=schema_id,
                    question=question,
                    intent=_intent_json(state),
                    validation=json.dumps(validation),
                    sql=None,
                    params_hash=None,
                    row_count=None,
                    cost_usd=state.get("cost_usd", 0.0),
                    model=self.model,
                    outcome="refused",
                )
            )
        return AskResult(
            trace_id=trace_id,
            schema_id=schema_id,
            question=question,
            intent=intent.model_dump(mode="json", exclude_defaults=True) if intent else None,
            validation=validation,
            sql=execution.sql if execution else None,
            params=execution.params if execution else None,
            columns=execution.result.columns if execution else [],
            rows=[list(r) for r in execution.result.rows] if execution else [],
            truncated=execution.result.truncated if execution else False,
            refusal=None if execution else refusal,
            cost_usd=state.get("cost_usd", 0.0),
            model=self.model,
            provenance=state.get("provenance"),
            prompt_truncation=truncation,
            tied_at_cutoff=execution.tied_at_cutoff if execution else False,
            tied_within_group=execution.tied_within_group if execution else False,
        )


class _OneRow:
    """The audit log as seen by one ask: it remembers whether that ask's row was written,
    so `ask` can add the error row exactly when no other path wrote one."""

    def __init__(self, log: AuditSink | None) -> None:
        self.log = log
        self.written = False

    @property
    def enabled(self) -> bool:
        return self.log is not None

    def record(self, entry: AuditEntry) -> None:
        if self.log is None:
            return
        self.log.record(entry)
        self.written = True


class _WithHidden:
    """The audit log for an ask with switched-off names: every row it writes lists them
    under "hidden" in its validation, whichever path wrote the row."""

    def __init__(self, log: AuditSink, hidden: list[str]) -> None:
        self.log = log
        self.hidden = hidden

    def record(self, entry: AuditEntry) -> None:
        validation = {**json.loads(entry.validation), "hidden": self.hidden}
        self.log.record(replace(entry, validation=json.dumps(validation)))


def _failure_reason(exc: Exception) -> str:
    """A short reason for the audit row. The exception's message is left out (a provider
    or driver message can carry request details); its type is enough to find the
    failure in the logs."""
    if isinstance(exc, PendingRequestError):
        return "no recording; the model request was exported for a simulated answer"
    if isinstance(exc, ReplayMissError):
        return "no recorded model answer (replay mode)"
    return f"ask failed: {type(exc).__name__}"


def _log_failed_query(trace_id: str, error: object) -> None:
    """The driver's message, for the operator in the server log; never in the answer or
    the ask log."""
    log.warning("query failed for ask %s: %s", trace_id, error)


def _as_form(result: LLMResult[Any]) -> LLMResult[Intent]:
    """A parsed answer as the full form, whichever form the call parsed it with."""
    value = result.value
    form = value if type(value) is Intent else intent_v4.to_form(value)
    return LLMResult[Intent](
        value=form,
        raw=result.raw,
        cost_usd=result.cost_usd,
        cost_source=result.cost_source,
        replayed=result.replayed,
        key=result.key,
        provenance=result.provenance,
    )


def _intent_json(state: AskState) -> str:
    intent = state.get("intent")
    return intent.model_dump_json(exclude_defaults=True) if intent else "null"


def _validation(state: AskState) -> dict[str, Any]:
    attempts = state.get("attempts", [])
    out: dict[str, Any] = {"ok": state.get("plan") is not None, "attempts": attempts}
    if state.get("budget_stopped"):
        out["stopped"] = state.get("refusal")
    return out
