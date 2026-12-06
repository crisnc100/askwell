"""Run the eval: every (schema, model, trial, system, item), checkpointed and budgeted.

A run lives in `evals/runs/<run_id>/` (gitignored): `results.jsonl` is the checkpoint,
so re-running the same run id resumes. In export mode, an item whose model request has
no recording is exported and left unfinished; import the answers and run again.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, make_url

from askwell.bench.compare import results_match
from askwell.bench.csv_path import AskwellCsvSystem, build_workspace, export_csv
from askwell.bench.items import (
    ROOT,
    EvalItem,
    default_gold,
    fieldservice_items,
    spider_items,
)
from askwell.bench.metrics import Outcome
from askwell.bench.spider import schema_for
from askwell.bench.systems import AskwellSystem, OneShotSystem, System, raw_sql
from askwell.config import Settings
from askwell.core.executor import readonly_engine, run
from askwell.core.features import SECOND_PASS_SWITCHES, Features
from askwell.llm.budget import (
    BudgetGuard,
    Checkpoint,
    ItemDeferred,
    ItemResult,
    run_checkpointed,
)
from askwell.llm.gateway import Gateway
from askwell.llm.simulate import PendingRequestError
from askwell.pipeline.service import AskService, SchemaConfig, build_gateway, load_schemas

# "ledgerline" is Askwell's system id, kept as recorded in the frozen reports and checkpoints.
SYSTEMS = ("ledgerline", "askwell_csv", "oneshot", "sql_agent")
CSV_DIR = ROOT / "data" / "csv"
RUNS_DIR = ROOT / "evals" / "runs"
EVAL_RECORDINGS = ROOT / "evals" / "recordings" / "eval"
EVAL_PENDING = ROOT / "evals" / "pending" / "eval"


@dataclass(frozen=True)
class Task:
    schema_id: str
    model: str
    trial: int
    system: str
    item: EvalItem
    prompt_version: str = ""
    registry_sha: str = ""
    agree: bool = False
    # With the second pass on: its prompt version and the slots switched on.
    second: str = ""

    @property
    def key(self) -> str:
        """The checkpoint key. It holds the prompt version, the registry's hash and a hash
        of everything that decides the item's score (question, gold SQL, category,
        ordering), so a result is reused only when none of them changed (a gold correction
        under the same item id is scored again)."""
        score_inputs = [
            self.item.question,
            self.item.gold_sql,
            self.item.category,
            self.item.ordered,
        ]
        if self.item.readings:
            score_inputs.append([reading.model_dump() for reading in self.item.readings])
        scored = json.dumps(score_inputs)
        item = hashlib.sha256(scored.encode()).hexdigest()
        key = (
            f"{self.schema_id}|{self.model}|t{self.trial}|{self.system}|{self.item.id}"
            f"|{self.prompt_version}|{self.registry_sha[:16]}|{item[:16]}"
        )
        # Only a second gold file adds its name, so default-gold runs still resume from
        # checkpoints written before --gold existed.
        if self.item.gold and self.item.gold != default_gold(self.schema_id):
            key += f"|gold={self.item.gold}"
        if self.agree:
            key += "|agree=1"
        if self.second:
            key += f"|second={self.second}"
        return key


def second_pass_for(features: Features) -> str:
    """What a checkpoint key records of the second pass: empty when it is off, else its
    prompt version and the second-pass switches that are on."""
    from askwell.pipeline import service as service_module

    if "second_pass" not in features:
        return ""
    slots = ",".join(sorted(features & SECOND_PASS_SWITCHES))
    return f"{service_module.SECOND_PROMPT_VERSION}:{slots}"


def prompt_version_for(system: str) -> str:
    """The prompt version a system sends now (read at call time, never cached)."""
    from askwell.bench import systems as systems_module
    from askwell.pipeline import service as service_module

    if system in ("ledgerline", "askwell_csv"):
        return str(service_module.PROMPT_VERSION)
    return str(systems_module.ONESHOT_PROMPT_VERSION)


@dataclass
class RunResult:
    run_id: str
    records: list[dict[str, Any]]
    deferred: Counter[str] = field(default_factory=Counter[str])
    aborted: bool = False
    abort_reason: str | None = None
    spent_usd: float = 0.0
    registry_hashes: dict[str, str] = field(default_factory=dict[str, str])
    systems: list[str] = field(default_factory=list[str])
    models: list[str] = field(default_factory=list[str])
    # askwell_csv: per schema, every table whose file failed the upload check, with its
    # problem codes, whether or not a scored question reads it.
    csv_load_failures: dict[str, dict[str, list[str]]] = field(
        default_factory=dict[str, dict[str, list[str]]]
    )
    trials: int = 1
    # Trials each schema was planned to run: every trial on a run of named items,
    # otherwise as `trials_for` says. Empty on a result built by hand.
    planned_trials: dict[str, int] = field(default_factory=dict[str, int])
    # Each schema's planned in-schema item ids. A deferred or unrun task leaves no
    # record, so question-level stats count from this list, not from the records.
    planned_items: dict[str, list[str]] = field(default_factory=dict[str, list[str]])

    def planned(self, schema_id: str) -> int:
        return self.planned_trials.get(schema_id, trials_for(schema_id, self.trials))


def _schemas(
    settings: Settings, schema_ids: list[str]
) -> tuple[dict[str, SchemaConfig], dict[str, str]]:
    configured = load_schemas(settings)
    out: dict[str, SchemaConfig] = {}
    hashes: dict[str, str] = {}
    for schema_id in schema_ids:
        # A Spider schema is always regenerated and checked against its committed hash,
        # even if config/schemas.yaml also lists it: a hand-edited registry must never
        # reach the benchmark.
        if schema_id in configured and not schema_id.startswith("spider_"):
            out[schema_id] = configured[schema_id]
            continue
        if not schema_id.startswith("spider_"):
            raise ValueError(f"unknown schema {schema_id!r}")
        config, digest = schema_for(schema_id.removeprefix("spider_"), features=settings.features)
        out[schema_id] = config
        hashes[schema_id] = digest
    return out, hashes


def items_for(schema_id: str, gold: Path | None = None) -> list[EvalItem]:
    if schema_id.startswith("spider_"):
        if gold is not None:
            raise ValueError(
                "Spider questions come from the pre-registered IDs; --gold is not used"
            )
        return spider_items(schema_id.removeprefix("spider_"))
    if schema_id == "fieldservice":
        return fieldservice_items(gold)
    raise ValueError(f"no gold set for schema {schema_id!r}")


def trials_for(schema_id: str, trials: int) -> int:
    """Fieldservice runs every trial asked for; Spider runs one (ADR-006)."""
    return trials if schema_id == "fieldservice" else 1


class _Gold:
    def __init__(self, engine: Engine, row_cap: int, timeout_s: float) -> None:
        self.engine = engine
        self.row_cap = row_cap
        self.timeout_s = timeout_s
        self._cache: dict[tuple[str, str], list[tuple[Any, ...]]] = {}

    def rows(self, item_id: str, sql: str) -> list[tuple[Any, ...]]:
        key = (item_id, sql)
        if key not in self._cache:
            self._cache[key] = run(
                self.engine,
                raw_sql(sql),
                timeout_s=self.timeout_s,
                row_cap=self.row_cap,
            ).rows
        return self._cache[key]

    def matching_readings(
        self, item: EvalItem, rows: list[tuple[Any, ...]], row_cap: int
    ) -> list[int]:
        queries = [(reading.gold_sql, reading.ordered) for reading in item.readings]
        if item.gold_sql is not None:
            queries = [(item.gold_sql, item.ordered)]
        return [
            index
            for index, (sql, ordered) in enumerate(queries)
            if results_match(rows, self.rows(item.id, sql), ordered=ordered, row_cap=row_cap)
        ]


def score(
    item: EvalItem,
    rows: list[tuple[Any, ...]],
    refused: bool,
    error: str | None,
    gold: _Gold,
    row_cap: int,
    *,
    clarification_rows: list[list[tuple[Any, ...]]] | None = None,
) -> Outcome:
    if clarification_rows is not None:
        return "clarified"
    if refused:
        return "refused"
    if error is not None:
        return "error"
    if item.category in ("in_schema", "ambiguous") and gold.matching_readings(item, rows, row_cap):
        return "correct"
    return "wrong"


def run_eval(
    settings: Settings,
    *,
    run_id: str,
    schema_ids: list[str],
    systems: list[str],
    mode: str,
    models: list[str],
    trials: int,
    budget_usd: float,
    progress: Callable[[str], None] = lambda _m: None,
    gold: Path | None = None,
    item_ids: set[str] | None = None,
) -> RunResult:
    """`gold` scores a second gold file for the one schema given, in place of its
    default gold set. `item_ids` runs those items only, each for every trial asked for,
    Spider included: a targeted gate (such as v03-roles-seen) needs repeats that the
    full Spider run (one trial, ADR-006) does not."""
    if gold is not None and len(schema_ids) != 1:
        raise ValueError("--gold takes exactly one schema")
    for system in systems:
        if system not in SYSTEMS:
            raise ValueError(f"unknown system {system!r}")
        if system == "sql_agent":
            raise NotImplementedError(
                "sql_agent is deferred: it needs a live model (multi-step tool calls "
                "can't be honestly simulated in one pass)"
            )
    schemas, hashes = _schemas(settings, schema_ids)
    registry_sha = {
        schema_id: hashlib.sha256(config.registry_path.read_bytes()).hexdigest()
        for schema_id, config in schemas.items()
    }
    chosen = {
        schema_id: [
            item
            for item in (items_for(schema_id) if gold is None else items_for(schema_id, gold))
            if item_ids is None or item.id in item_ids
        ]
        for schema_id in schema_ids
    }
    if item_ids is not None:
        missing = sorted(item_ids - {i.id for items in chosen.values() for i in items})
        if missing:
            raise ValueError(f"no schema given has these items: {', '.join(missing)}")
    planned = {s: trials if item_ids else trials_for(s, trials) for s in schema_ids}
    agree_on = "agree" in settings.features
    second = second_pass_for(settings.features)
    tasks = [
        Task(
            schema_id,
            model,
            trial,
            system,
            item,
            prompt_version_for(system),
            registry_sha[schema_id],
            agree=agree_on and system in ("ledgerline", "askwell_csv"),
            second=second if system in ("ledgerline", "askwell_csv") else "",
        )
        for schema_id in schema_ids
        for model in models
        for trial in range(1, planned[schema_id] + 1)
        for system in systems
        for item in chosen[schema_id]
    ]
    engines: dict[str, Engine] = {}
    golds: dict[str, _Gold] = {}
    built: dict[tuple[str, str, str], System] = {}

    def engine(schema_id: str) -> Engine:
        if schema_id not in engines:
            engines[schema_id] = readonly_engine(schemas[schema_id].db_url)
            golds[schema_id] = _Gold(engines[schema_id], settings.row_cap, settings.query_timeout_s)
        return engines[schema_id]

    def system_for(task: Task) -> System:
        key = (task.schema_id, task.system, task.model)
        if key not in built:
            store = EVAL_RECORDINGS / task.schema_id / f"{task.system}.jsonl"
            pending = EVAL_PENDING / task.schema_id / task.system
            gateway = build_gateway(
                settings, mode, store_path=store, pending_dir=pending, budget_usd=budget_usd
            )
            if task.system == "askwell_csv":
                engine(task.schema_id)  # the gold runs on the source database
                built[key] = _csv_system(settings, task, schemas[task.schema_id], gateway)
            elif task.system == "ledgerline":
                service = AskService(
                    settings,
                    {task.schema_id: schemas[task.schema_id]},
                    gateway,
                    audit=None,
                    model=task.model,
                )
                service.use_engine(task.schema_id, engine(task.schema_id))
                built[key] = AskwellSystem(service, task.schema_id)
            else:
                service = AskService(
                    settings,
                    {task.schema_id: schemas[task.schema_id]},
                    gateway,
                    audit=None,
                    model=task.model,
                )
                built[key] = OneShotSystem(
                    gateway,
                    engine(task.schema_id),
                    service.registry(task.schema_id),
                    task.model,
                    settings.now.date().isoformat(),
                    settings.row_cap,
                    settings.query_timeout_s,
                )
        return built[key]

    deferred: Counter[str] = Counter()

    def work(task: Task, guard: BudgetGuard) -> ItemResult:
        system = system_for(task)
        try:
            answer = system.answer(task.item, task.trial, guard)
        except PendingRequestError as exc:
            deferred[f"{task.schema_id}/{task.system}"] += 1
            raise ItemDeferred(task.key) from exc
        outcome = score(
            task.item,
            answer.rows,
            answer.refused,
            answer.error,
            golds[task.schema_id],
            settings.row_cap,
            clarification_rows=answer.clarification_rows,
        )
        record = {
            "key": task.key,
            "schema_id": task.schema_id,
            "model": task.model,
            "trial": task.trial,
            "system": task.system,
            "item_id": task.item.id,
            "gold": task.item.gold,
            "category": task.item.category,
            "difficulty": task.item.difficulty,
            "outcome": outcome,
            "cost_usd": answer.cost_usd,
            "latency_ms": answer.latency_ms,
            "error": answer.error,
            "sql": answer.sql,
            "detail": answer.detail,
            "provenance": answer.provenance,
        }
        if answer.clarification_rows is not None:
            # One entry per offer preserves one-to-one matching without saving result values.
            record["clarification_matches"] = [
                golds[task.schema_id].matching_readings(task.item, rows, settings.row_cap)
                for rows in answer.clarification_rows
            ]
            if task.item.category == "ambiguous":
                record["reading_count"] = len(task.item.readings)
        progress(f"{task.key}: {outcome}")
        return ItemResult(record=record, cost_usd=answer.cost_usd)

    planned_items = {
        schema_id: [item.id for item in items if item.category == "in_schema"]
        for schema_id, items in chosen.items()
    }
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "config.json").write_text(
        json.dumps(
            {
                "schemas": schema_ids,
                "systems": systems,
                "mode": mode,
                "models": models,
                "trials": trials,
                "budget_usd": budget_usd,
                "features": sorted(settings.features),
                "gold": str(gold) if gold is not None else None,
                "registry_hashes": hashes,
                # The checkpoint may hold entries from an earlier run under the same id;
                # these say which belong to this one, for reading it back later.
                "planned_trials": planned,
                "planned_items": planned_items,
                "task_keys": [task.key for task in tasks],
            },
            indent=2,
        )
        + "\n"
    )
    try:
        outcome = run_checkpointed(
            tasks, lambda t: t.key, work, Checkpoint(run_dir / "results.jsonl"), budget_usd
        )
    finally:
        for eng in engines.values():
            eng.dispose()
        for system in built.values():
            if isinstance(system, AskwellCsvSystem):
                system.close()
    csv_failures = {
        key[0]: dict(system.workspace.failed)
        for key, system in built.items()
        if isinstance(system, AskwellCsvSystem) and system.workspace.failed
    }
    (run_dir / "outcome.json").write_text(
        json.dumps(
            {
                "aborted": outcome.aborted,
                "abort_reason": outcome.abort_reason,
                "deferred": dict(deferred),
                "csv_load_failures": csv_failures,
            },
            indent=2,
        )
        + "\n"
    )
    return RunResult(
        run_id=run_id,
        records=outcome.records,
        deferred=deferred,
        aborted=outcome.aborted,
        abort_reason=outcome.abort_reason,
        spent_usd=outcome.spent_usd,
        registry_hashes=hashes,
        systems=systems,
        models=models,
        trials=trials,
        planned_trials=planned,
        planned_items=planned_items,
        csv_load_failures=csv_failures,
    )


def _csv_system(
    settings: Settings, task: Task, config: SchemaConfig, gateway: Gateway
) -> AskwellCsvSystem:
    """The CSV path for a schema stored in SQLite: its tables exported to data/csv/, then
    uploaded as they are (askwell/bench/csv_path.py)."""
    url = make_url(config.db_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise ValueError(f"askwell_csv needs a SQLite schema, not {task.schema_id}")
    base = CSV_DIR / task.schema_id
    files = export_csv(Path(url.database), base / "files")
    workspace = build_workspace(files, base / "workspace", features=settings.features)
    service = AskService(settings, {}, gateway, audit=None, model=task.model)
    return AskwellCsvSystem(service, task.schema_id, workspace, settings.now)


def pending_counts() -> dict[str, int]:
    """Exported, unanswered requests per schema/system directory."""
    counts: dict[str, int] = {}
    if not EVAL_PENDING.exists():
        return counts
    for directory in sorted(p for p in EVAL_PENDING.glob("*/*") if p.is_dir()):
        n = sum(1 for f in directory.glob("*.json") if not f.name.endswith(".answer.json"))
        if n:
            counts[str(directory.relative_to(EVAL_PENDING))] = n
    return counts


def default_run_dir(run_id: str) -> Path:
    return RUNS_DIR / run_id
