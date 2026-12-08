"""The eval report: a metrics table with 95% intervals, every Askwell miss with its
triage tag, and every question where a baseline beat Askwell.

Spider items are cited by ID only (e.g. `spider:123`, the index in dev.json); their
text is never written. A run with simulated model answers says so at the top.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

from askwell.bench.items import ROOT, default_gold
from askwell.bench.metrics import (
    ItemOutcome,
    Rate,
    _right_by_question,
    mcnemar_exact,
    question_level,
    summarise,
    summarise_ambiguous,
)
from askwell.bench.run import RunResult
from askwell.bench.systems import SECOND_PASS_REASONS
from askwell.config import get_settings
from askwell.gold import REFUSAL_CATEGORIES

REPORTS_DIR = ROOT / "evals" / "reports"
TRIAGE_DIR = ROOT / "evals" / "triage"
FLOORS_FILE = ROOT / "evals" / "floors.yaml"
METRIC_LABELS = {
    "execution_accuracy": "Execution accuracy",
    "wrong_answer_rate_given_answered": "Wrong answers among answered",
}
SECOND_PASS_LABELS = {
    "model_refused": "the model refused",
    "fill_invalid": "a fill was invalid",
    "fills_disagreed": "the two fills disagreed",
    "query_failed": "the query failed",
    "budget_stopped": "the budget stopped it",
    "unknown": "not recorded",
}
TRIAGE_TAGS = ("grammar_gap", "misread", "validator_false_reject", "builder_bug", "gold_issue")


# Askwell's own systems: the registry path and the CSV upload path. Their misses are
# listed and triaged; a baseline's are not.
ASKWELL_SYSTEMS = ("ledgerline", "askwell_csv")


def load_triage(schema_id: str) -> dict[str, dict[str, Any]]:
    """`evals/triage/<schema>.yaml`: item id -> {tag, note}, written after a run. An entry
    may also hold `runs: {run id: {tag, note}}`, notes written for one run only, since a
    question can miss for a different reason in each run."""
    path = TRIAGE_DIR / f"{schema_id}.yaml"
    if not path.exists():
        return {}
    data: dict[str, dict[str, Any]] = yaml.safe_load(path.read_text()) or {}
    for item_id, entry in data.items():
        runs: dict[str, dict[str, str]] = entry.get("runs") or {}
        tags = [(item_id, entry.get("tag"))] if "tag" in entry or not runs else []
        tags += [(f"{item_id} in {run}", e.get("tag")) for run, e in runs.items()]
        for where, tag in tags:
            if tag not in TRIAGE_TAGS:
                raise ValueError(f"{path.name}: {where} has tag {tag!r}")
    return data


def triage_for(entry: dict[str, Any], run_id: str) -> tuple[str, str]:
    """The tag and note for one run's miss: the note written for that run if there is one,
    otherwise the entry's general note, otherwise untriaged."""
    own = (entry.get("runs") or {}).get(run_id)
    if own is not None:
        return str(own["tag"]), str(own.get("note", ""))
    if "tag" in entry:
        return str(entry["tag"]), str(entry.get("note", ""))
    return "untriaged", ""


def floor_checks(
    table: list[dict[str, Any]],
    path: Path | None = None,
    default_model: str | None = None,
    prompt_versions: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """Each schema's floors from `evals/floors.yaml`, checked on Askwell's row for the
    configured default model, never on whichever model sorts first. With
    no default model given, a schema is checked only if it has exactly one model row.
    An entry may name its `schema` and a `gold` file; with no `gold` it checks the
    schema's default gold, so a held-out run never borrows the seen set's verdict."""
    source = path or FLOORS_FILE
    if not source.exists():
        return []
    config: dict[str, Any] = yaml.safe_load(source.read_text()) or {}
    out: list[dict[str, Any]] = []
    for name, entry in config.items():
        schema_id = entry.get("schema", name)
        gold = entry.get("gold")
        wanted = gold or default_gold(schema_id)
        rows = [
            r
            for r in table
            if r["schema"] == schema_id
            and r["system"] == "ledgerline"
            and (r.get("gold") or default_gold(schema_id)) == wanted
        ]
        if default_model is not None:
            rows = [r for r in rows if r.get("model") == default_model]
        if len(rows) != 1:
            continue
        row = rows[0]
        checks = []
        for metric, bound in entry["floors"].items():
            value = row[metric]["rate"]
            if "min" in bound:
                ok = value is not None and value >= bound["min"]
                rule = f">= {bound['min'] * 100:.0f}%"
            else:
                ok = value is not None and value <= bound["max"]
                rule = f"<= {bound['max'] * 100:.0f}%"
            checks.append({"metric": metric, "rule": rule, "rate": row[metric], "met": ok})
        note, cause, next_step = entry.get("status_note"), entry.get("cause"), entry.get("next")
        # The written text explains one prompt version's results; a run made with another
        # keeps its computed verdict and says which version it used instead.
        written = entry.get("prompt_version")
        used = (prompt_versions or {}).get(schema_id)
        if written and used and used != [written]:
            note = f"with prompt{'s' if len(used) > 1 else ''} {', '.join(used)}"
            cause = next_step = None
        out.append(
            {
                "schema": schema_id,
                "gold": gold,
                "model": row.get("model"),
                "met": all(c["met"] for c in checks),
                "checks": checks,
                "status_note": note,
                "cause": cause,
                "next": next_step,
            }
        )
    return out


def _prompt_versions(records: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Per schema, the prompt versions Askwell's records were made with, read from each
    record's checkpoint key (its sixth part; see `Task.key`)."""
    found: dict[str, set[str]] = defaultdict(set)
    for record in records:
        parts = str(record.get("key", "")).split("|")
        if record["system"] == "ledgerline" and len(parts) > 5:
            found[str(record["schema_id"])].add(parts[5])
    return {schema: sorted(versions) for schema, versions in found.items()}


def _is_spider(record: dict[str, Any]) -> bool:
    return str(record["schema_id"]).startswith("spider_")


def _public_refusal(record: dict[str, Any]) -> str | None:
    """Refusal text can quote data values ("name the breed: X, Y or Z"). For Spider
    items, whose data must never be committed, only the reason codes are kept."""
    refusal = record["detail"].get("refusal")
    if refusal is None or not _is_spider(record):
        return refusal
    codes = record["detail"].get("issue_codes") or []
    return f"refused ({', '.join(codes)})" if codes else "refused (unanswerable)"


def _public_error(record: dict[str, Any]) -> str | None:
    """Database errors can quote values too; Spider items keep only the fact."""
    error = record["error"]
    if error is None or not _is_spider(record):
        return error
    return "execution error"


def _second_pass_reason(detail: dict[str, Any]) -> str | None:
    """Why the second pass did not answer, or None when it did not run or answered.
    Records from before the reason was recorded read "unknown", except a failed query,
    which they did record."""
    ran = detail.get("second_pass")
    if ran is None or ran == "answered":
        return None
    recorded = detail.get("second_pass_reason")
    if recorded is not None:
        return str(recorded)
    return "query_failed" if ran == "failed" else "unknown"


def _second_pass_counts(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per schema, gold, system and model: how many asks went to the second pass, how
    many it answered, and its non-answers by reason."""
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        if record["system"] in ASKWELL_SYSTEMS and "second_pass" in record["detail"]:
            key = (record["schema_id"], _gold(record), record["system"], record["model"])
            groups[key].append(record["detail"])
    out: list[dict[str, Any]] = []
    for (schema_id, gold, system, model), details in sorted(groups.items()):
        reasons: dict[str, int] = defaultdict(int)
        for detail in details:
            reason = _second_pass_reason(detail)
            if reason is not None:
                reasons[reason] += 1
        out.append(
            {
                "schema": schema_id,
                "gold": gold,
                "system": system,
                "model": model,
                "ran": len(details),
                "answered": sum(_second_pass_reason(d) is None for d in details),
                "not_answered": dict(sorted(reasons.items())),
            }
        )
    return out


def simulation_note(records: list[dict[str, Any]]) -> str | None:
    # Every attempt counts: a retry can come from a different source than the first
    # answer, and either alone may carry the simulation mark.
    marks: list[dict[str, str]] = []
    for r in records:
        if r.get("provenance"):
            marks.append(r["provenance"])
        marks += [p for p in (r.get("detail") or {}).get("attempt_provenance", []) if p]
    pairs = sorted({(m["simulated_by"], m["standing_in_for"]) for m in marks})
    if not pairs:
        return None
    described = "; ".join(f"simulated by {by}, standing in for {target}" for by, target in pairs)
    return f"Model responses {described}. This is not an OpenRouter measurement."


SQL_AGENT_NOT_RUN = (
    "sql_agent baseline not run: needs a live model (multi-step tool calls can't be "
    "honestly simulated in one pass)."
)


def run_notes(result: RunResult, simulated: bool) -> list[str]:
    """Plain statements of what this run did not measure, shown under the title."""
    notes: list[str] = []
    if "sql_agent" not in result.systems:
        notes.append(SQL_AGENT_NOT_RUN)
    if simulated and len(result.models) == 1:
        notes.append(
            f"One target model ({result.models[0]}). A second model runs once there is an "
            "OpenRouter key: simulating a second vendor with the same stand-in would add "
            "no real diversity."
        )
    if simulated and result.trials == 1:
        notes.append(
            "Trials: 1. Repeating trials with the same stand-in would measure the "
            "stand-in's variance, not the target model's."
        )
    return notes


def _gold(record: dict[str, Any]) -> str:
    """Records from runs before --gold carry no gold name: they used the default."""
    return str(record.get("gold") or default_gold(str(record["schema_id"])))


def build(result: RunResult) -> dict[str, Any]:
    groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in result.records:
        key = (record["schema_id"], _gold(record), record["system"], record["model"])
        groups[key].append(record)
    table = []
    ambiguous = []
    for (schema_id, gold, system, model), records in sorted(groups.items()):
        outcomes = [
            ItemOutcome(
                r["item_id"],
                r["category"],
                r["outcome"],
                r["cost_usd"],
                r["latency_ms"],
                r.get("clarification_matches", ()),
                r.get("reading_count", 0),
            )
            for r in records
        ]
        group = {"schema": schema_id, "system": system, "model": model, "gold": gold}
        standard_trials = {r["trial"] for r in records if r["category"] != "ambiguous"}
        if standard_trials:
            table.append({**group, "trials": len(standard_trials), **summarise(outcomes)})
        ambiguous_trials = {r["trial"] for r in records if r["category"] == "ambiguous"}
        if ambiguous_trials:
            ambiguous.append(
                {**group, "trials": len(ambiguous_trials), **summarise_ambiguous(outcomes)}
            )

    misses = []
    for record in result.records:
        if record["category"] == "ambiguous":
            continue
        if record["system"] not in ASKWELL_SYSTEMS or record["outcome"] == "correct":
            continue
        if record["category"] in REFUSAL_CATEGORIES and record["outcome"] == "refused":
            continue
        tag, note = triage_for(
            load_triage(record["schema_id"]).get(record["item_id"], {}), result.run_id
        )
        second: dict[str, Any] = {}
        reason = _second_pass_reason(record["detail"])
        if reason is not None:
            second = {
                "second_pass_reason": reason,
                "second_pass_fills": record["detail"].get("second_pass_fills", []),
                "second_pass_issue_codes": record["detail"].get("second_pass_issue_codes", []),
            }
        misses.append(
            {
                "schema": record["schema_id"],
                "system": record["system"],
                "gold": _gold(record),
                "item_id": record["item_id"],
                "trial": record["trial"],
                "model": record["model"],
                "outcome": record["outcome"],
                "issue_codes": record["detail"].get("issue_codes", []),
                "refusal": _public_refusal(record),
                "error": _public_error(record),
                "tag": tag,
                "note": note,
                **second,
            }
        )

    by_item: dict[tuple[str, str, str, int, str], dict[str, str]] = defaultdict(dict)
    for record in result.records:
        if record["category"] == "ambiguous":
            continue
        key = (
            record["schema_id"],
            _gold(record),
            record["model"],
            record["trial"],
            record["item_id"],
        )
        by_item[key][record["system"]] = record["outcome"]
    wins = [
        {"schema": s, "gold": g, "model": m, "trial": t, "item_id": i, "system": system}
        for (s, g, m, t, i), outcomes in sorted(by_item.items())
        for system, outcome in sorted(outcomes.items())
        if system != "ledgerline"
        and outcome == "correct"
        and outcomes.get("ledgerline") not in (None, "correct")
    ]
    csv_failures: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for schema_id, tables in result.csv_load_failures.items():
        csv_failures[schema_id].update(tables)
    # A resumed run builds no system for work already done; its records still name the
    # tables their questions needed.
    for record in result.records:
        for table_name, codes in record["detail"].get("failed_tables", {}).items():
            csv_failures[record["schema_id"]][table_name] = codes
    simulation = simulation_note(result.records)
    extra: dict[str, Any] = {"csv_load_failures": dict(csv_failures)} if csv_failures else {}
    if ambiguous:
        extra["ambiguous"] = ambiguous
    second_pass = _second_pass_counts(result.records)
    if second_pass:
        extra["second_pass"] = second_pass
    if result.trials > 1:
        extra["question_level"] = [
            {
                "schema": schema_id,
                "system": system,
                "model": model,
                "gold": gold,
                "right": Rate(
                    *question_level(
                        records,
                        result.planned(schema_id),
                        result.planned_items.get(schema_id, ()),
                    )
                ).to_dict(),
            }
            for (schema_id, gold, system, model), records in sorted(groups.items())
            if result.planned_items.get(schema_id)
            or any(r["category"] != "ambiguous" for r in records)
        ]
    return {
        "run_id": result.run_id,
        "gold_files": sorted({_gold(r) for r in result.records}),
        "simulation": simulation,
        "notes": run_notes(result, simulation is not None),
        "trials": result.trials,
        "status": "aborted at budget"
        if result.aborted
        else ("partial" if result.deferred else "complete"),
        "abort_reason": result.abort_reason,
        "deferred": dict(result.deferred),
        "spent_usd": result.spent_usd,
        "registry_hashes": result.registry_hashes,
        "table": table,
        "floors": floor_checks(
            table,
            default_model=get_settings().default_model,
            prompt_versions=_prompt_versions(result.records),
        ),
        "misses": misses,
        "baseline_wins": wins,
        **extra,
    }


def _pct(rate: dict[str, Any]) -> str:
    if rate["rate"] is None:
        return "n/a"
    low, high = rate["ci95"]
    return (
        f"{rate['rate'] * 100:.1f}% [{low * 100:.0f}-{high * 100:.0f}] ({rate['n']}/{rate['of']})"
    )


def _by_reason_order(counts: dict[str, int]) -> list[tuple[str, int]]:
    order = [*SECOND_PASS_REASONS, "unknown"]
    return sorted(
        counts.items(), key=lambda kv: (order.index(kv[0]) if kv[0] in order else len(order), kv[0])
    )


def _with_second_pass(why: str, miss: dict[str, Any]) -> str:
    """A miss's reason, saying which pass it came from once a second pass ran: the refusal
    shown is the first pass's, and the second pass's own reason follows it."""
    reason = miss.get("second_pass_reason")
    if reason is None:
        return why
    if reason == "query_failed":
        return f"{why} (second pass)"
    label = SECOND_PASS_LABELS.get(reason, reason)
    parts = []
    if miss.get("second_pass_fills"):
        parts.append(f"fills: {', '.join(miss['second_pass_fills'])}")
    if miss.get("second_pass_issue_codes"):
        parts.append(f"codes: {', '.join(miss['second_pass_issue_codes'])}")
    more = f" ({'; '.join(parts)})" if parts else ""
    return f"first pass: {why}; second pass: {label}{more}"


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    if report["simulation"]:
        # First line on purpose: nobody should read a number before knowing it is simulated.
        lines += [f"> **{report['simulation']}**", ""]
    lines += [f"# Eval report `{report['run_id']}`", ""]
    for note in report["notes"]:
        lines.append(f"- {note}")
    if report["notes"]:
        lines.append("")
    if report.get("gold_files"):
        lines += [f"Gold: {', '.join(f'`{g}`' for g in report['gold_files'])}.", ""]
    lines += [
        f"Status: {report['status']}. Spend: ${report['spent_usd']:.4f}.",
        "Rates show the value, the Wilson 95% interval, and the counts. Trials are pooled.",
        "",
        "| Schema | System | Model | Trials | Coverage | Exec. accuracy | Acc. given attempted "
        "| False refusals | Wrong given answered | Refusal recall | Exec. errors | Gold |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["table"]:
        lines.append(
            f"| {row['schema']} | {row['system']} | {row['model']} | {row['trials']} "
            f"| {_pct(row['coverage'])} | {_pct(row['execution_accuracy'])} "
            f"| {_pct(row['accuracy_given_attempted'])} | {_pct(row['false_refusal_rate'])} "
            f"| {_pct(row['wrong_answer_rate_given_answered'])} | {_pct(row['refusal_recall'])} "
            f"| {_pct(row['execution_error_rate'])} | {row.get('gold', '')} |"
        )
    if any(row.get("asked_instead_of_answering_rate") is not None for row in report["table"]):
        lines += ["", "## Asked instead of answering", ""]
        for row in report["table"]:
            rate = row.get("asked_instead_of_answering_rate")
            if rate is not None:
                lines.append(
                    f"- {row['schema']}, {row['system']}, {row['model']}, {row.get('gold', '')} "
                    f"— {_pct(rate)}"
                )
    if report.get("ambiguous"):
        lines += [
            "",
            "## Ambiguous questions",
            "",
            "| Schema | System | Model | Gold | Asked well | Answered without asking "
            "| Wrong | Refused | Wrong among answered |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for row in report["ambiguous"]:
            lines.append(
                f"| {row['schema']} | {row['system']} | {row['model']} | {row['gold']} "
                f"| {_pct(row['asked_well'])} | {_pct(row['answered_without_asking'])} "
                f"| {_pct(row['wrong'])} | {_pct(row['refused'])} "
                f"| {_pct(row['wrong_answer_rate_given_answered'])} |"
            )
    for floor in report.get("floors", []):
        verdict = "met" if floor["met"] else "not met"
        lines += [
            "",
            f"## Floor check: {floor['schema']}, "
            f"{floor['gold'] + ', ' if floor.get('gold') else ''}{floor['model']} "
            "(v0.1 acceptance floor)",
            "",
        ]
        for check in floor["checks"]:
            mark = "met" if check["met"] else "NOT met"
            label = METRIC_LABELS.get(check["metric"], check["metric"])
            lines.append(f"- {label} {check['rule']}: {_pct(check['rate'])}, {mark}")
        lines.append("")
        note = f" {floor['status_note']}" if floor["status_note"] else ""
        lines.append(f"Result: **{verdict}**{note}.")
        if floor["cause"]:
            lines.append(f"Why: {floor['cause']}")
        if floor["next"]:
            lines.append(f"Next: {floor['next']}")
    if report.get("second_pass"):
        lines += [
            "",
            "## Second pass: why it did not answer",
            "",
            "Every ask that went to the second pass, refusal questions included.",
            "",
            "| Schema | System | Model | Gold | Ran | Answered | Not answered, by reason |",
            "|---|---|---|---|---|---|---|",
        ]
        for row in report["second_pass"]:
            reasons = ", ".join(
                f"{SECOND_PASS_LABELS.get(reason, reason)}: {n}"
                for reason, n in _by_reason_order(row["not_answered"])
            )
            lines.append(
                f"| {row['schema']} | {row['system']} | {row['model']} | {row['gold']} "
                f"| {row['ran']} | {row['answered']} | {reasons or 'none'} |"
            )
    # Old name kept: scripts/check_replay_report.py compares against the frozen replay report.
    lines += ["", "## Ledgerline misses", ""]
    if not report["misses"]:
        lines.append("None.")
    for miss in report["misses"]:
        fallback = "asked instead of answering" if miss["outcome"] == "clarified" else "rows differ"
        why = miss["refusal"] or miss["error"] or ", ".join(miss["issue_codes"]) or fallback
        why = _with_second_pass(why, miss)
        lines.append(
            f"- `{miss['item_id']}` ({miss['schema']}, {miss['gold']}, trial {miss['trial']}"
            f"{'' if miss['system'] == 'ledgerline' else ', ' + miss['system']}): "
            f"{miss['outcome']}"
            f" — {why}. Tag: **{miss['tag']}**{'. ' + miss['note'] if miss['note'] else ''}"
        )
    lines += ["", "## Where a baseline beat Ledgerline", ""]
    if not report["baseline_wins"]:
        lines.append("None.")
    for win in report["baseline_wins"]:
        lines.append(
            f"- `{win['item_id']}` ({win['schema']}, {win['gold']}, trial {win['trial']}): "
            f"{win['system']}"
        )
    if report.get("question_level"):
        lines += [
            "",
            "## Question-level accuracy",
            "",
            "A question counts as right when it is right in more than half of its planned "
            "trials; a trial that did not finish counts as not right. "
            "The interval is over distinct questions.",
            "",
            "| Schema | System | Model | Right | Gold |",
            "|---|---|---|---|---|",
        ]
        for row in report["question_level"]:
            lines.append(
                f"| {row['schema']} | {row['system']} | {row['model']} "
                f"| {_pct(row['right'])} | {row.get('gold') or ''} |"
            )
    if report.get("csv_load_failures"):
        lines += [
            "",
            "## Tables the CSV path could not load (their questions count as refused)",
            "",
        ]
        for schema, tables in sorted(report["csv_load_failures"].items()):
            for table_name, codes in sorted(tables.items()):
                lines.append(f"- {schema}: `{table_name}`: {', '.join(codes)}")
    if report["registry_hashes"]:
        lines += ["", "## Spider registries (generated by `registry init`, unedited, draft)", ""]
        for schema, digest in sorted(report["registry_hashes"].items()):
            lines.append(f"- {schema}: `{digest}`")
    return "\n".join(lines) + "\n"


def write(report: dict[str, Any], out_dir: Path = REPORTS_DIR) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"{report['run_id']}.md"
    js = out_dir / f"{report['run_id']}.json"
    md.write_text(render_markdown(report), encoding="utf-8")
    js.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
    return md, js


def compare_runs(before: RunResult, after: RunResult) -> list[dict[str, Any]]:
    """Per schema, gold, system and model present in both runs: question-level right or
    not against each run's planned trials, paired on the same questions, with the exact
    McNemar p-value."""

    def by_key(result: RunResult) -> dict[tuple[str, str, str, str], dict[str, bool]]:
        groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for record in result.records:
            key = (record["schema_id"], _gold(record), record["system"], record["model"])
            groups[key].append(record)
        return {
            key: _right_by_question(
                records, result.planned(key[0]), result.planned_items.get(key[0], ())
            )
            for key, records in groups.items()
            if result.planned_items.get(key[0])
            or any(r["category"] != "ambiguous" for r in records)
        }

    old, new = by_key(before), by_key(after)
    out: list[dict[str, Any]] = []
    for key in sorted(old.keys() & new.keys()):
        questions = sorted(old[key].keys() & new[key].keys())
        pairs = [(old[key][q], new[key][q]) for q in questions]
        only_after = sum(not b and a for b, a in pairs)
        only_before = sum(b and not a for b, a in pairs)
        schema_id, gold, system, model = key
        out.append(
            {
                "schema": schema_id,
                "gold": gold,
                "system": system,
                "model": model,
                "questions": len(questions),
                "before_right": sum(b for b, _ in pairs),
                "after_right": sum(a for _, a in pairs),
                "only_after": only_after,
                "only_before": only_before,
                "both": sum(b and a for b, a in pairs),
                "neither": sum(not b and not a for b, a in pairs),
                "p_value": mcnemar_exact(only_after, only_before),
            }
        )
    return out
