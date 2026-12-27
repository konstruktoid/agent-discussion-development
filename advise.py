#!/usr/bin/env python3
"""Produce advice whose evidence has been checked before anyone acts on it.

One session drafts. A script checks the evidence. Two reviewers work blind, in
separate directories, with no shell, no web access, and no sight of each other.
The author answers each finding, and a reviewer may reply once to a refusal.
See README.md for the method and ORCHESTRATION.md for operation and limits.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import itertools
import json
import os
import posixpath
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, NoReturn, TypeVar

import check_claims as cc

T = TypeVar("T")

ROOT = Path(__file__).resolve().parent
ADVICE_DIR = ROOT / "advice"
DECISIONS = ADVICE_DIR / "DECISIONS.tsv"

TOPIC_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}")
MAX_FINDINGS = 5
MAX_WORDS = 1200
AGENT_TIMEOUT = 3600
USD_PER_AI_CREDIT = 0.01

STATE_FIELDS = (
    "date",
    "phase",
    "participant",
    "interface",
    "model",
    "seconds",
    "turns",
    "denials",
    "cost",
    "unit",
)
DECISION_FIELDS = (
    "date",
    "topic",
    "disposition",
    "url",
    "findings",
    "accepted",
    "recheck",
)
PACKET = ("CRITERIA.md", "draft.md", "claims.json", "checks.json", "sources")

CLAUDE_READ = ("Read", "Grep", "Glob")
CLAUDE_WEB = ("WebSearch", "WebFetch")
CLAUDE_AUTHOR = (*CLAUDE_READ, *CLAUDE_WEB, "Write", "Edit")
COPILOT_READ = "view,grep,glob"
COPILOT_RESEARCH = COPILOT_READ + ",web_search,web_fetch"
# Copilot's web_search is served by this built-in server; the other one is turned off.
COPILOT_UNUSED_SERVER = "githubiq"

OUTPUTS = ("forecast", "suggestion", "both")
VERDICTS = {
    "disproved": ("because", "instead", "risk", "evidence"),
    "unsupported": ("because", "check"),
    "stands": ("reason",),
}
ANSWERS = {"concede": ("reason",), "defend": ("reason", "evidence"), "correct": ("reason", "corrected")}
NEWLY = re.compile(r"\b(newly|adds? or strengthens?|new requirements?)\b", re.IGNORECASE)
INTERACTIVE = re.compile(
    r"\b(weak(?:er|en|ens|ened)?|cancel\w*|conflict\w*|undo\w*|undone|overrid\w*|interfer\w*|contradict\w*"
    r"|already (?:enables?|sets?|applies|configures?)|existing settings?)\b",
    re.IGNORECASE,
)
EFFECTS = ("cancels", "overrides", "weakens", "none")
REFERENCE = re.compile(r"\b(P\d+):(C\d+)\b")
URL_QUOTE = re.compile(r"(https?://[^\s\"“”<>]+?)\s*:?\s*(?:\"([^\"]+)\"|“([^”]+)”)")
SAVED_SOURCE = re.compile(
    r"positions/(P\d+)/sources/([A-Za-z0-9][A-Za-z0-9._-]*)\s*:?\s*(?:\"([^\"]+)\"|“([^”]+)”)?"
)
WEAK_CONFIDENCE = ("Guessing", "Unsourced")
PANEL_SIZE = (2, 4)
SUB_QUESTIONS = (3, 5)
PREDICTIONS = (5, 10)
MAX_QUESTION_CHARS = 500
FAMILIES = (
    ("anthropic", ("claude", "opus", "sonnet", "haiku", "fable")),
    ("openai", ("gpt", "o1", "o3", "o4", "codex")),
    ("google", ("gemini",)),
    ("xai", ("grok",)),
)


class AdviseError(RuntimeError):
    """A condition that stops the run and is the operator's to resolve."""


@dataclass(frozen=True)
class Participant:
    """A named session type: the interface that runs it and the pinned model."""

    name: str
    interface: str
    model: str


@dataclass(frozen=True)
class Reply:
    """What one agent session returned."""

    text: str
    turns: int | None = None
    denials: int | None = None
    cost: float | None = None
    unit: str = "-"


# Reading agent output


def parse_claude(stdout: str) -> Reply:
    """Read the single result object that Claude Code prints."""
    data = json.loads(stdout)
    if isinstance(data, list):
        data = next(
            (item for item in reversed(data) if item.get("type") == "result"), {}
        )
    reply = Reply(
        text=data.get("result") or "",
        turns=data.get("num_turns"),
        denials=len(data.get("permission_denials") or []),
        cost=data.get("total_cost_usd"),
        unit="usd",
    )
    subtype = data.get("subtype", "success")
    if data.get("is_error") or subtype != "success":
        # An API error keeps the subtype "success" and explains itself in the text.
        reason = reply.text if subtype == "success" else subtype
        raise AgentFailure(reply, reason or data.get("terminal_reason") or "error")
    return reply


def parse_copilot(stdout: str) -> Reply:
    """Read the JSONL events that Copilot CLI prints."""
    text, nano, turns = "", None, 0
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        data = event.get("data") or {}
        if event.get("type") == "assistant.message":
            turns += 1
            text = data.get("content") or text
        elif event.get("type") == "session.usage_checkpoint":
            nano = data.get("totalNanoAiu", nano)
    return Reply(
        text=text,
        turns=turns,
        cost=None if nano is None else nano / 1e9,
        unit="ai-credit",
    )


class AgentFailure(AdviseError):
    """An agent session that failed, possibly after spending money."""

    def __init__(self, reply: Reply, reason: str) -> None:
        super().__init__(reason)
        self.reply = reply


def extract_json(text: str, key: str) -> dict[str, Any]:
    """Find the JSON object holding the key, whatever surrounds it."""
    # Long Markdown in a JSON string often carries raw line breaks, which strict decoding rejects.
    decoder = json.JSONDecoder(strict=False)
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and key in value:
            return value
    raise AdviseError(f"the reply holds no JSON object with {key!r}")


# Running agents


def author_command(
    author: Participant,
    topic_dir: Path,
    files: tuple[str, ...],
    context: Path | None,
    budget: float,
) -> list[str]:
    """Build the author's command: web access, no shell, and named files only."""
    command = [
        "claude", "-p", "--model", author.model, "--restricted", "--strict-mcp-config",
        "--permission-mode", "dontAsk", "--tools", ",".join(CLAUDE_AUTHOR),
        "--allowedTools", "WebSearch", "WebFetch", *(f"Edit(/{topic_dir / name})" for name in files),
        "--max-budget-usd", str(budget), "--no-session-persistence", "--output-format", "json",
    ]  # fmt: skip
    if context:
        command += ["--add-dir", str(context)]
    return command


def reviewer_command(reviewer: Participant, prompt: str, budget: float) -> list[str]:
    """Build a reviewer's command: read-only, no shell, no web, no servers."""
    if reviewer.interface == "claude":
        return [
            "claude", "-p", "--model", reviewer.model, "--restricted", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--tools", ",".join(CLAUDE_READ),
            "--max-budget-usd", str(budget), "--no-session-persistence", "--output-format", "json",
        ]  # fmt: skip
    return [
        "copilot", "-p", prompt, "--model", reviewer.model,
        f"--available-tools={COPILOT_READ}", f"--allow-tool={COPILOT_READ}",
        "--disable-builtin-mcps", "--no-custom-instructions", "--no-ask-user",
        "--no-color", "--output-format=json",
    ]  # fmt: skip


def panel_command(
    member: Participant, prompt: str, web: bool, context: Path | None, budget: float,
    excluded: list[str] | None = None,
) -> list[str]:
    """Build a panel member's command: no shell, no writes, and the web only when asked."""
    if member.interface == "claude":
        tools = (*CLAUDE_READ, *CLAUDE_WEB) if web else CLAUDE_READ
        command = [
            "claude", "-p", "--model", member.model, "--restricted", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--tools", ",".join(tools),
            *(("--allowedTools", *CLAUDE_WEB) if web else ()),
            "--max-budget-usd", str(budget), "--no-session-persistence", "--output-format", "json",
        ]  # fmt: skip
    else:
        tools = COPILOT_RESEARCH if web else COPILOT_READ
        servers = (
            ["--allow-all-urls", *(f"--deny-url={url}" for url in excluded or ()),
             "--disable-mcp-server", COPILOT_UNUSED_SERVER]
            if web
            else ["--disable-builtin-mcps"]
        )  # fmt: skip
        command = [
            "copilot", "-p", prompt, "--model", member.model,
            f"--available-tools={tools}", f"--allow-tool={tools}", "--deny-tool=shell", *servers,
            "--no-custom-instructions", "--no-ask-user", "--no-color", "--output-format=json",
        ]  # fmt: skip
    if context:
        command += ["--add-dir", str(context)]
    return command


def append_row(path: Path, fields: tuple[str, ...], row: dict[str, Any]) -> None:
    """Append one row to a tab-separated file, with a header if it is new."""
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fields, delimiter="\t", lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerow(
            {key: "-" if row.get(key) is None else row[key] for key in fields}
        )


def run_agent(
    participant: Participant,
    command: list[str],
    prompt: str,
    cwd: Path,
    topic_dir: Path,
    phase: str,
) -> Reply:
    """Run one session, keep its transcript, and record what it cost."""
    print(f"{phase}: {participant.name} ({participant.interface}, {participant.model})")
    logs = topic_dir / ".logs"
    logs.mkdir(mode=0o700, exist_ok=True)
    stdin = prompt if participant.interface == "claude" else ""
    started = time.monotonic()
    try:
        done = subprocess.run(
            command, cwd=cwd, input=stdin, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=AGENT_TIMEOUT, check=False,
        )  # fmt: skip
    except FileNotFoundError as error:
        raise AdviseError(f"{command[0]} is not installed") from error
    except subprocess.TimeoutExpired as error:
        raise AdviseError(
            f"{participant.name} ran longer than {AGENT_TIMEOUT} seconds"
        ) from error
    seconds = round(time.monotonic() - started)
    stem = f"{phase}-{participant.name}"
    (logs / f"{stem}.json").write_text(done.stdout, encoding="utf-8")
    (logs / f"{stem}.err").write_text(done.stderr, encoding="utf-8")

    failure = f"exit status {done.returncode}" if done.returncode else ""
    try:
        reply = (parse_claude if participant.interface == "claude" else parse_copilot)(
            done.stdout
        )
    except AgentFailure as error:
        reply, failure = error.reply, str(error)
    except (json.JSONDecodeError, AttributeError):
        reply, failure = Reply(""), failure or "unreadable output"
    # A failed session can still cost money, so the row is written either way.
    row = {
        "date": dt.date.today().isoformat(),
        "phase": phase,
        "participant": participant.name,
    }
    row |= {
        "interface": participant.interface,
        "model": participant.model,
        "seconds": seconds,
    }
    row |= {
        "turns": reply.turns,
        "denials": reply.denials,
        "cost": reply.cost,
        "unit": reply.unit,
    }
    append_row(topic_dir / "state.tsv", STATE_FIELDS, row)
    if failure:
        raise AdviseError(
            f"{participant.name} failed in {phase}: {failure}. See {logs / stem}.err"
        )
    if reply.denials:
        print(
            f"  warning: {reply.denials} tool calls were refused. See {logs / stem}.json",
            file=sys.stderr,
        )
    return reply


# Validating what agents wrote


def _texts(item: Any, fields: tuple[str, ...], label: str) -> dict[str, str]:
    if not isinstance(item, dict):
        raise AdviseError(f"{label} is not an object")
    for field in fields:
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise AdviseError(f"{label} has no {field}")
    return {field: item[field].strip() for field in fields}


def validate_findings(data: dict[str, Any], slot: str) -> list[dict[str, Any]]:
    """Check a review and give each finding an identifier."""
    raw = data["findings"]
    if not isinstance(raw, list):
        raise AdviseError("findings is not a list")
    if len(raw) > MAX_FINDINGS:
        raise AdviseError(f"{len(raw)} findings, and the limit is {MAX_FINDINGS}")
    findings = []
    for number, item in enumerate(raw, 1):
        finding_id = f"{slot.upper()}{number}"
        fields = _texts(
            item, ("finding", "evidence", "consequence", "settled_by"), finding_id
        )
        findings.append({"id": finding_id, "claim": item.get("claim"), **fields})
    return findings


def _by_id(items: Any, expected: set[str], label: str) -> dict[str, dict[str, Any]]:
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise AdviseError(f"{label} is not a list of objects")
    ids = [item.get("id") for item in items]
    if len(ids) != len(set(ids)) or set(ids) != expected:
        raise AdviseError(f"{label} must answer each of {sorted(expected)} once")
    return {item["id"]: item for item in items}


def validate_responses(
    data: dict[str, Any], expected: set[str]
) -> dict[str, dict[str, Any]]:
    """Check that every finding is answered, and every refusal has evidence."""
    responses = _by_id(data.get("responses"), expected, "responses")
    for finding_id, item in responses.items():
        if item.get("action") not in ("accept", "refute"):
            raise AdviseError(f"{finding_id} action must be accept or refute")
        _texts(
            item,
            ("reason", "evidence") if item["action"] == "refute" else ("reason",),
            finding_id,
        )
    return responses


def validate_rebuttals(
    data: dict[str, Any], expected: set[str]
) -> dict[str, dict[str, Any]]:
    """Check that every refusal is answered, and every upheld finding has evidence."""
    rebuttals = _by_id(data.get("rebuttals"), expected, "rebuttals")
    for finding_id, item in rebuttals.items():
        if item.get("verdict") not in ("withdraw", "uphold"):
            raise AdviseError(f"{finding_id} verdict must be withdraw or uphold")
        _texts(
            item,
            ("reason", "evidence") if item["verdict"] == "uphold" else ("reason",),
            finding_id,
        )
    return rebuttals


def validate_programs(claims: list[dict[str, Any]], label: str) -> None:
    """Refuse a command whose program is not installed where the evidence check will run it."""
    if missing := cc.missing_programs(claims, cc.sandbox_available()):
        raise AdviseError(
            f"{label}: {', '.join(missing)}, which is not installed where commands run "
            f"({cc.SANDBOX_PATH if cc.sandbox_available() else 'PATH'}): "
            "use an installed program such as grep, or leave the check out"
        )


def field_citations(data: Any) -> set[str]:
    """The claims cited in a position's settings, interactions, base rates and settled predictions, as sent."""
    cited = set()
    # A model decides how deeply its reply nests, so recursion could exhaust the stack.
    pending = [("", data)]
    while pending:
        key, value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.items())
        elif isinstance(value, list):
            pending.extend(("", item) for item in value)
        elif isinstance(value, str) and key in ("claim", "held_claim", "interaction_claim"):
            cited.add(value)
    return cited


def validate_draft(topic_dir: Path, name: str = "draft.md", elsewhere: set[str] = frozenset()) -> None:
    """Check that the draft and the claims file agree with each other.

    A load-bearing claim cited only elsewhere in the reply counts, once the draft itself cites a load-bearing claim.
    """
    claims = {claim["id"]: claim for claim in cc.load_claims(topic_dir / "claims.json")}
    draft = topic_dir / name
    if not draft.is_file():
        raise AdviseError(f"{name} does not exist")
    text = draft.read_text(encoding="utf-8")
    # Accept [C1] and [C1, C2].
    cited = {
        name
        for group in re.findall(r"\[(C\d+(?:\s*,\s*C\d+)*)\]", text)
        for name in re.findall(r"C\d+", group)
    }
    if unknown := sorted(cited - claims.keys()):
        raise AdviseError(f"{name} cites claims that do not exist: {', '.join(unknown)}")
    validate_programs(list(claims.values()), name)
    load_bearing = {claim_id for claim_id, claim in claims.items() if claim["load_bearing"]}
    if unused := sorted(load_bearing - cited - (elsewhere if load_bearing & cited else set())):
        raise AdviseError(f"{name} does not cite load-bearing claims: {', '.join(unused)}")
    if (words := len(text.split())) > MAX_WORDS:
        print(
            f"  warning: {name} is {words} words, and the limit is {MAX_WORDS}",
            file=sys.stderr,
        )


def _is_probability(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= 1
    )


def validate_predictions(raw: Any, today: dt.date | None = None) -> list[dict[str, str]]:
    """Check a list of predictions and number them."""
    low, high = PREDICTIONS
    if not isinstance(raw, list) or not low <= len(raw) <= high:
        raise AdviseError(f"predictions must be a list of {low} to {high}")
    predictions = []
    for number, item in enumerate(raw, 1):
        label = f"F{number}"
        fields = _texts(
            item, ("question", "date", "resolution_source", "comparison_class"), label
        )
        try:
            date = dt.date.fromisoformat(fields["date"])
        except ValueError as error:
            raise AdviseError(f"{label} date must be YYYY-MM-DD") from error
        if today and date <= today:
            raise AdviseError(f"{label} resolves on {date}, which is not in the future")
        baseline = item.get("baseline")
        if baseline is not None and (not isinstance(baseline, str) or not baseline.strip()):
            raise AdviseError(f"{label} baseline must be text, or left out")
        if NEWLY.search(fields["question"]) and not baseline:
            raise AdviseError(
                f"{label} asks what a revision newly requires, so it needs a baseline: the edition checked, "
                "its date, and what it says now about the item"
            )
        predictions.append({"id": label, **fields, **({"baseline": baseline.strip()} if baseline else {})})
    return predictions


def validate_frame(
    data: Any, forecast: bool, today: dt.date | None = None
) -> dict[str, Any]:
    """Check the sub-questions and predictions, and number the predictions."""
    if not isinstance(data, dict):
        raise AdviseError("the frame is not an object")
    subs = data.get("sub_questions")
    low, high = SUB_QUESTIONS
    if (
        not isinstance(subs, list)
        or not low <= len(subs) <= high
        or not all(isinstance(item, str) and item.strip() for item in subs)
    ):
        raise AdviseError(f"sub_questions must be {low} to {high} non-empty strings")
    premise = data.get("premise") or ""
    if not isinstance(premise, str):
        raise AdviseError("premise must be a string, empty if the question stands")
    named = data.get("benchmarks") or []
    if (
        not isinstance(named, list)
        or len(named) > 6
        or not all(isinstance(item, str) and item.strip() for item in named)
    ):
        raise AdviseError("benchmarks must be a list of up to 6 non-empty strings, empty if the question names none")
    deferred = data.get("predictions_deferred") or ""
    if not isinstance(deferred, str):
        raise AdviseError("predictions_deferred must be a string, empty if the predictions are given here")
    skipped = data.get("forecast_skipped") or ""
    if not isinstance(skipped, str):
        raise AdviseError("forecast_skipped must be a string, empty unless the reader controls the outcome")
    head = {
        "premise": premise.strip(),
        "sub_questions": [item.strip() for item in subs],
        "benchmarks": list(dict.fromkeys(item.strip() for item in named)),
        "predictions_deferred": deferred.strip(),
        "forecast_skipped": skipped.strip(),
    }
    raw = data.get("predictions") or []
    if not forecast:
        if raw or head["predictions_deferred"] or head["forecast_skipped"]:
            raise AdviseError("predictions belong only to --output forecast or both")
        return head | {"predictions": []}
    if head["forecast_skipped"]:
        if raw or head["predictions_deferred"]:
            raise AdviseError("a skipped forecast has no predictions and none deferred")
        return head | {"predictions": []}
    if head["predictions_deferred"]:
        if raw:
            raise AdviseError("give predictions or predictions_deferred, not both")
        return head | {"predictions": []}
    return head | {"predictions": validate_predictions(raw, today)}


COVERAGE = ("required", "not_required", "unknown")
HELD = ("yes", "no", "unknown")
EVIDENCE = ("publisher", "mapping")
DEFAULTS = ("on", "off", "varies", "unknown")


def validate_settings(
    data: dict[str, Any], benchmarks: list[str], claims: dict[str, dict[str, Any]], label: str
) -> list[dict[str, Any]]:
    """Check that each proposed setting says, per benchmark, whether it is required, and cites the claim."""
    items = data.get("settings")
    if not benchmarks:
        return []
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise AdviseError(
            f"{label} must list the settings it proposes, each with its coverage by {', '.join(benchmarks)}; "
            "an empty list if it proposes none"
        )
    settings = []
    for item in items:
        name = item.get("name")
        coverage = item.get("coverage")
        if not isinstance(name, str) or not name.strip():
            raise AdviseError(f"{label} has a setting without a name")
        value = _setting_value(item, name.strip(), label)
        if not isinstance(coverage, dict) or set(coverage) != set(benchmarks):
            raise AdviseError(f"{label} setting {name} must give its coverage by each of {', '.join(benchmarks)}")
        held = item.get("held", "unknown")
        if held not in HELD:
            raise AdviseError(f"{label} setting {name}: held must be one of {', '.join(HELD)}")
        held_claim = None
        if held == "yes":
            held_claim = item.get("held_claim")
            _evidence_claim(claims, held_claim, f"setting {name}, held", label)
            if not claims[held_claim].get("load_bearing"):
                raise AdviseError(f"{label} setting {name}, held: must cite a load-bearing claim")
        entries = {}
        for benchmark in benchmarks:
            entry = coverage[benchmark]
            status = entry.get("status") if isinstance(entry, dict) else None
            if status not in COVERAGE:
                raise AdviseError(f"{label} setting {name}, {benchmark}: status must be one of {', '.join(COVERAGE)}")
            if status == "unknown":
                entries[benchmark] = {"status": status}
                continue
            where = f"setting {name}, {benchmark}"
            _evidence_claim(claims, entry.get("claim"), where, label)
            if not claims[entry["claim"]].get("load_bearing"):
                raise AdviseError(f"{label} {where} must cite a load-bearing claim, so that the others can attack it")
            version = entry.get("version")
            if not isinstance(version, str) or not version.strip():
                raise AdviseError(f"{label} {where} must name the edition checked, such as RHEL 10 STIG V1R3")
            evidence = entry.get("evidence")
            if evidence not in EVIDENCE:
                raise AdviseError(
                    f"{label} {where} must say whether its evidence is the benchmark's own text (publisher) "
                    "or a ComplianceAsCode mapping of it (mapping)"
                )
            entries[benchmark] = {
                "status": status, "claim": entry["claim"], "version": version.strip(), "evidence": evidence,
            }  # fmt: skip
        interaction = item.get("interaction_claim")
        _evidence_claim(claims, interaction, f"setting {name}, interaction", label)
        if not claims[interaction].get("load_bearing"):
            raise AdviseError(
                f"{label} setting {name}, interaction: must cite a load-bearing claim about how it combines with "
                "what the collection already sets, or that you found no interaction"
            )
        default = item.get("distribution_default")
        if not isinstance(default, dict) or default.get("status") not in DEFAULTS:
            raise AdviseError(
                f"{label} setting {name}: distribution_default must have a status of {', '.join(DEFAULTS)}"
            )
        shown_default = {"status": "unknown"}
        if default["status"] != "unknown":
            _evidence_claim(claims, default.get("claim"), f"setting {name}, distribution default", label)
            detail = default.get("detail")
            if not isinstance(detail, str) or not detail.strip():
                raise AdviseError(f"{label} setting {name}: distribution_default must say on which distributions")
            shown_default = {"status": default["status"], "detail": detail.strip(), "claim": default["claim"]}
        found = {
            "name": name.strip(), "value": value, "held": held, "coverage": entries,
            "interaction_claim": interaction, "distribution_default": shown_default,
        }  # fmt: skip
        settings.append(found | ({"held_claim": held_claim} if held_claim else {}))
    return settings


def setting_name(text: str) -> str:
    """A setting's name without its value, so that slub_debug=P and slub_debug count as one setting."""
    return re.split(r"\s*[=:]\s*", text.strip(), maxsplit=1)[0].casefold()


NAMED_VALUE = re.compile(r"([^\s=]+)\s*=\s*(.+)")


def _setting_value(item: dict[str, Any], name: str, label: str) -> str:
    """A proposed setting's value, empty for one that takes none; the name must not repeat it."""
    value = item.get("value")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise AdviseError(
            f"{label} setting {name}: value must be a string holding the value alone, empty if the setting takes none"
        )
    value = value.strip()
    repeated = value and re.search(rf"[\s:=]{re.escape(value)}$", name, re.IGNORECASE)
    if repeated or NAMED_VALUE.fullmatch(name) or re.fullmatch(r"(?:\S+\s+)?[^\s:=]+:\s+.+", name):
        raise AdviseError(
            f"{label} setting {name}: give the value in value only, and the name without it or a colon; "
            "a mount option is named with its path, such as /tmp noexec"
        )
    return value


def _name_and_value(item: dict[str, Any]) -> tuple[str, str]:
    """A setting's name and value; a position saved before settings had a value field holds both in its name."""
    name, value = item["name"].strip(), item.get("value")
    if value is None:
        found = NAMED_VALUE.fullmatch(name)
        name, value = found.groups() if found else (name, "")
    return " ".join(name.split()), " ".join(value.split())


def _without_value_in_name(name: str, value: str, valued: list[tuple[str, str]]) -> tuple[str, str]:
    """A setting's name and value, told apart when a name without a value is another setting's name and value.

    The tool may come first, so sysctl kernel.kptr_restrict=2 is kernel.kptr_restrict with the value 2. Any other word
    is kept, because cron.service ProtectSystem=strict is not the same setting as ProtectSystem=strict.
    """
    if not value:
        for tool in ("", r"(?:sysctl|sshd)\s+"):
            for other, its_value in valued:
                written = rf"{tool}{re.escape(other)}\s*[\s:=]\s*{re.escape(its_value)}"
                if re.fullmatch(written, name, re.IGNORECASE):
                    return other, its_value
    return name, value


def validate_interactions(
    data: dict[str, Any], claims: dict[str, dict[str, Any]], label: str, required: bool
) -> list[dict[str, Any]]:
    """For a question about existing settings, require each group sharing a mechanism checked for precedence."""
    items = data.get("interactions")
    if not required:
        return []
    if not isinstance(items, list) or not items or not all(isinstance(item, dict) for item in items):
        raise AdviseError(
            f"{label} must list in interactions each group of settings that share a mechanism, which one takes "
            "precedence, what the group does, and a sourced, load-bearing claim"
        )
    found = []
    for number, item in enumerate(items, 1):
        where = f"interaction {number}"
        fields = interaction_fields(item, f"{label} {where}")
        _evidence_claim(claims, item.get("claim"), where, label)
        if not claims[item["claim"]].get("load_bearing"):
            raise AdviseError(f"{label} {where} must cite a load-bearing claim, so that the others can attack it")
        found.append({**fields, "claim": item["claim"]})
    return found


def interaction_fields(item: Any, where: str) -> dict[str, Any]:
    """Check one interaction's mechanism, precedence, settings and effect, without its claim."""
    texts = _texts(item, ("mechanism", "precedence"), where)
    pair = item.get("settings")
    if (
        not isinstance(pair, list)
        or len(pair) < 2
        or not all(isinstance(name, str) and name.strip() for name in pair)
        or len({setting_name(name) for name in pair}) < 2
    ):
        raise AdviseError(
            f"{where} must name at least two different settings, not one setting with and without a value"
        )
    if item.get("effect") not in EFFECTS:
        raise AdviseError(f"{where}: effect must be one of {', '.join(EFFECTS)}")
    return {**texts, "settings": [name.strip() for name in pair], "effect": item["effect"]}


def validate_probabilities(
    data: dict[str, Any], ids: list[str], label: str
) -> dict[str, float]:
    """Check that there is one probability for each prediction and nothing else."""
    probabilities = data.get("probabilities")
    if not ids and not probabilities:
        return {}
    if not isinstance(probabilities, dict) or set(probabilities) != set(ids):
        raise AdviseError(
            f"{label} must give one probability for each of {', '.join(ids) or 'none'}"
        )
    for key, value in probabilities.items():
        if not _is_probability(value):
            raise AdviseError(f"{label} probability for {key} must be from 0 to 1")
    return {key: float(probabilities[key]) for key in ids}


def _evidence_claim(
    claims: dict[str, dict[str, Any]], cited: Any, what: str, label: str,
    need: str = "cite a claim with a source or a command, or leave out what rests only on an unsourced claim",
) -> None:  # fmt: skip
    """Refuse a citation of a claim that has neither a source nor a command to check it."""
    if not isinstance(cited, str) or cited not in claims:
        raise AdviseError(f"{label} {what} must cite one of its claims")
    if not (claims[cited].get("source") or claims[cited].get("check")):
        raise AdviseError(f"{label} {what} cites {cited}, which has no source or command: {need}")


def _count(item: Any, where: str) -> tuple[int, int]:
    """Read a count of comparable cases, events out of of."""
    events, total = (item.get("events"), item.get("of")) if isinstance(item, dict) else (None, None)
    whole = all(isinstance(n, int) and not isinstance(n, bool) for n in (events, total))
    if not whole or not 0 <= events <= total or total < 1:
        raise AdviseError(
            f"{where} must count comparable cases: events and of, whole numbers with 0 <= events <= of and of "
            "at least 1"
        )
    return events, total


def validate_base_rates(
    data: dict[str, Any], ids: list[str], claims: dict[str, dict[str, Any]], label: str
) -> dict[str, dict[str, Any]]:
    """Check that each prediction has the model's own base rate and a sourced claim behind it."""
    rates = data.get("base_rates")
    if not ids and not rates:
        return {}
    if not isinstance(rates, dict) or set(rates) != set(ids):
        raise AdviseError(f"{label} must give one base rate for each of {', '.join(ids)}")
    found: dict[str, dict[str, Any]] = {}
    for key, item in rates.items():
        if isinstance(item, dict) and "none_found" in item:
            reason = item["none_found"]
            if set(item) != {"none_found"} or not isinstance(reason, str) or not reason.strip():
                raise AdviseError(
                    f"{label} base rate for {key} must be a rate and a claim, or only none_found with a reason"
                )
            found[key] = {"none_found": reason.strip()}
            continue
        events, total = _count(item, f"{label} base rate for {key}")
        _evidence_claim(
            claims, item.get("claim"), f"base rate for {key}", label,
            "cite a claim that counts comparable cases, from a source",
        )  # fmt: skip
        found[key] = {"events": events, "of": total, "rate": events / total, "claim": item["claim"]}
    return {key: found[key] for key in ids}


def validate_resolved(
    data: dict[str, Any], ids: list[str], claims: dict[str, dict[str, Any]], label: str
) -> dict[str, dict[str, str]]:
    """Check the predictions a model found already settled, each with its answer and a sourced claim."""
    items = data.get("resolved") or {}
    if not isinstance(items, dict) or not set(items) <= set(ids):
        raise AdviseError(f"{label} resolved must map predictions among {', '.join(ids) or 'none'}")
    for key, item in items.items():
        if not isinstance(item, dict) or item.get("answer") not in ("yes", "no"):
            raise AdviseError(f"{label} resolved {key} must have the answer yes or no")
        _evidence_claim(claims, item.get("claim"), f"resolved {key}", label)
    return {key: {"answer": items[key]["answer"], "claim": items[key]["claim"]} for key in ids if key in items}


def checkable(evidence: str, confirmed: set[str]) -> bool:
    """Whether evidence quotes a page or saved source, or cites a claim the evidence check confirmed."""
    if URL_QUOTE.search(evidence):
        return True
    if any(plain or curly for _, _, plain, curly in SAVED_SOURCE.findall(evidence)):
        return True
    return any(f"{position}:{claim}" in confirmed for position, claim in REFERENCE.findall(evidence))


def validate_challenges(
    data: dict[str, Any], expected: set[str], claims: dict[str, set[str]], label: str,
    unverified: set[str] = frozenset(), confirmed: set[str] | None = None,
) -> list[dict[str, str]]:
    """Check that every expected claim was attacked once, and every disproof names evidence.

    A claim the evidence check could not confirm, by a found quote or a passed command, cannot stand. Given
    confirmed, a disproof's evidence must quote a page or saved source, or cite a claim in confirmed.
    """
    items = data.get("challenges")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise AdviseError(f"{label} challenges is not a list of objects")
    named = [item.get("claim") for item in items]
    if not all(isinstance(name, str) for name in named):
        raise AdviseError(f"{label} must name each claim as a string such as P1:C1")
    if len(named) != len(set(named)) or set(named) != expected:
        raise AdviseError(
            f"{label} must give one verdict for each of {', '.join(sorted(expected)) or 'none'}"
        )
    challenges = []
    for item in items:
        verdict = item.get("verdict")
        if not isinstance(verdict, str) or verdict not in VERDICTS:
            raise AdviseError(f"{label} verdict on {item['claim']} must be disproved or stands")
        if verdict == "stands" and item["claim"] in unverified:
            raise AdviseError(
                f"{label} lets {item['claim']} stand, but the evidence check found neither its quote nor a passed "
                "command: give unsupported with the check that would settle it, or disproved with evidence"
            )
        fields = _texts(item, VERDICTS[verdict], f"{label} on {item['claim']}")
        for position, claim in REFERENCE.findall(fields.get("evidence", "")):
            if claim not in claims.get(position, set()):
                raise AdviseError(f"{label} cites {position}:{claim}, which does not exist")
        if verdict == "disproved" and confirmed is not None and not checkable(fields["evidence"], confirmed):
            raise AdviseError(
                f"{label} disproves {item['claim']} with nothing the script can check: quote a page as URL "
                '"exact words" or a saved source as positions/Pn/sources/FILE: "exact words", or cite a claim '
                f"the evidence check confirmed ({', '.join(sorted(confirmed)) or 'none'}); a path into the "
                "collection alone is not checked, so without one of these give unsupported or stands"
            )
        challenges.append({"claim": item["claim"], "verdict": verdict, **fields})
    return challenges


def validate_replies(
    data: dict[str, Any], expected: set[str], claims: dict[str, set[str]], label: str,
    counted: set[str] = frozenset(), restate: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Check that every disproved claim is answered once, and every defence names evidence.

    A correction of a claim that is the model's own base rate gives the corrected count, and a correction of a
    claim its interactions cite re-states each of those interactions, in order.
    """
    restate = restate or {}
    items = data.get("replies")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise AdviseError(f"{label} replies is not a list of objects")
    named = [item.get("claim") for item in items]
    if not all(isinstance(name, str) for name in named):
        raise AdviseError(f"{label} must name each claim as a string such as P1:C1")
    if len(named) != len(set(named)) or set(named) != expected:
        raise AdviseError(f"{label} must answer each of {', '.join(sorted(expected)) or 'none'} once")
    replies = []
    for item in items:
        verdict = item.get("verdict")
        if not isinstance(verdict, str) or verdict not in ANSWERS:
            raise AdviseError(f"{label} answer on {item['claim']} must be concede, defend or correct")
        fields = _texts(item, ANSWERS[verdict], f"{label} on {item['claim']}")
        for position, claim in REFERENCE.findall(fields.get("evidence", "")):
            if claim not in claims.get(position, set()):
                raise AdviseError(f"{label} cites {position}:{claim}, which does not exist")
        count = {}
        if verdict == "correct" and (item["claim"] in counted or "count" in item):
            events, total = _count(item.get("count"), f"{label} correction of {item['claim']}, a base rate, count")
            count = {"count": {"events": events, "of": total}}
        restated = {}
        if verdict == "correct" and item["claim"] in restate:
            rows = item.get("interactions")
            owed = restate[item["claim"]]
            if not isinstance(rows, list) or len(rows) != owed:
                raise AdviseError(
                    f"{label} correction of {item['claim']} must re-state in interactions each of the {owed} "
                    "interactions that cite it, in the order of your position, as the corrected claim makes them"
                )
            where = f"{label} correction of {item['claim']}, interaction"
            restated = {
                "interactions": [interaction_fields(row, f"{where} {number}") for number, row in enumerate(rows, 1)]
            }
        elif "interactions" in item:
            raise AdviseError(
                f"{label} on {item['claim']}: only a correction of a claim your interactions cite re-states them"
            )
        replies.append({"claim": item["claim"], "verdict": verdict, **fields, **count, **restated})
    return replies


def validate_base_rate_replies(
    data: dict[str, Any], owed: dict[str, set[str]], label: str
) -> dict[str, dict[str, str]]:
    """Check that a model that found no base rate adopts another model's, or says why not, for each one owed."""
    items = data.get("base_rate_replies") or {}
    if not isinstance(items, dict) or set(items) != set(owed):
        raise AdviseError(
            f"{label} must answer, in base_rate_replies, each base rate another model found where you found "
            f"none: {', '.join(sorted(owed)) or 'none'}"
        )
    found = {}
    for key, item in items.items():
        if isinstance(item, dict) and set(item) == {"adopt"} and isinstance(item["adopt"], str) \
                and item["adopt"] in owed[key]:
            found[key] = {"adopt": item["adopt"]}
        elif isinstance(item, dict) and set(item) == {"not_adopted"} and isinstance(item["not_adopted"], str) \
                and item["not_adopted"].strip():
            found[key] = {"not_adopted": item["not_adopted"].strip()}
        else:
            raise AdviseError(
                f"{label} base rate reply for {key} must be adopt, one of {', '.join(sorted(owed[key]))}, "
                "or not_adopted with a reason"
            )
    return found


def validate_command_replies(data: dict[str, Any], failed: set[str], label: str) -> dict[str, dict[str, str]]:
    """Check that a model answers each of its base-rate claims whose command failed: explained, or left blocked."""
    items = data.get("command_replies") or {}
    if not isinstance(items, dict) or set(items) != set(failed):
        raise AdviseError(
            f"{label} must answer, in command_replies, each base-rate claim whose command failed: "
            f"{', '.join(sorted(failed)) or 'none'}"
        )
    found = {}
    for key, item in items.items():
        if not (isinstance(item, dict) and len(item) == 1 and set(item) <= {"explained", "blocked"}):
            raise AdviseError(f"{label} command reply for {key} must be explained or blocked, with a reason")
        (kind, reason), = item.items()
        if not isinstance(reason, str) or not reason.strip():
            raise AdviseError(f"{label} command reply for {key} must give a reason")
        found[key] = {kind: reason.strip()}
    return found


def validate_final(
    data: dict[str, Any], ids: list[str], claims: dict[str, set[str]], label: str,
    owed: dict[str, set[str]] | None = None, failed: set[str] = frozenset(),
) -> dict[str, Any]:
    """Check a final position, its probabilities, and what is left unresolved."""
    final = _texts(data, ("position", "changed"), label)
    unresolved = data.get("unresolved")
    if not isinstance(unresolved, str):
        raise AdviseError(f"{label} unresolved must be a string, empty if none")
    validate_references(final["position"], claims, label)
    probabilities = validate_probabilities(data, ids, label)
    return {
        **final, "unresolved": unresolved.strip(), "probabilities": probabilities,
        "base_rate_replies": validate_base_rate_replies(data, owed or {}, label),
        "command_replies": validate_command_replies(data, failed, label),
    }  # fmt: skip


# An apostrophe inside a word is part of an address, as in O'Reilly; any other one closes a quotation.
WEB_ADDRESS = re.compile(r"https?://(?:[^\s\"'<>)\]]|'(?=[\w%])(?!https?://))+", re.IGNORECASE)
# Text after an excluded address that makes it another address: r-docs, r2, C++ and C_(x), but not r. or r` or r**.
CONTINUES = re.compile(r"[-._~]*(?:[^\W_]|[+#]|&(?!#?\w+;))|_\(\w|,_[^\W_]")
TRACKING = re.compile(r"(?:utm_\w+|gclid|fbclid|msclkid)(?:=|$)")
EXCLUDABLE = re.compile(r"(?:https?://)?(?:[^/?#@\s]*@)?[\w.-]*[^\W_][\w.-]*(?::\d+)?(?:[/?#]\S*)?", re.IGNORECASE)


def exclusions(urls: list[str]) -> list[str]:
    """The addresses to exclude, without closing punctuation; refuse one whose host could match nothing or too much."""
    found = [url.strip().rstrip(".,;:!?'\"") for url in urls]
    for url in found:
        if not EXCLUDABLE.fullmatch(url):
            raise AdviseError(
                f"--exclude-url {url!r} must name one host, such as example.com/page: no wildcard and no IPv6 address"
            )
    return found


def _url_parts(url: str) -> tuple[str, str, list[str]]:
    """A URL's host without credentials or port, its normalised path, and its query parameters, in lower case.

    Both an excluded and a cited address end at the first character that WEB_ADDRESS stops at.
    """
    bare = re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE)
    bare = re.split(r"[#\\\"<>)\]]|'(?![\w%])|'(?=https?://)", bare, maxsplit=1, flags=re.IGNORECASE)[0]
    address, _, query = bare.partition("?")
    authority, _, path = address.partition("/")
    host = re.match(r"[\w.-]*", urllib.parse.unquote(authority).rpartition("@")[2]).group().casefold().rstrip("._-")
    path = posixpath.normpath("/" + urllib.parse.unquote(path).lstrip("/")).casefold()
    parameters = [urllib.parse.unquote(part).casefold() for part in re.split(r"&(?:amp;)?|;", query) if part]
    return host.removeprefix("www."), "" if path == "/" else path, parameters


def _covers(excluded: str, text: str) -> bool:
    """Whether the text is the excluded one, or that and something that does not continue its last name."""
    return text.startswith(excluded) and not CONTINUES.match(text[len(excluded):])


def under_url(url: str, prefix: str) -> bool:
    """Whether a URL is the prefix or under it; a prefix with a query covers its page with those parameters."""
    host, path, parameters = _url_parts(url)
    prefix_host, prefix_path, prefix_parameters = _url_parts(prefix)
    if not host or host != prefix_host:
        return False
    wanted = [part for part in prefix_parameters if not TRACKING.match(part)]
    if wanted:
        return path == prefix_path and all(any(_covers(part, given) for given in parameters) for part in wanted)
    return not prefix_path or _covers(prefix_path, path)


def refuse_excluded(text: str, excluded: list[str], label: str) -> None:
    """Refuse a reply that cites a URL the person excluded, so a test question cannot lean on its own answer."""
    # JSON writes a line break or a tab as a backslash and a letter, which would join two addresses into one.
    text = re.sub(r"\\[nrt]", " ", text)
    # In a shell command an apostrophe is written \', '\'' or '"'"', with more backslashes when the reply is JSON.
    text = re.sub(r"""'\\+''|'\\*"'\\*"'|\\+'""", "'", text)
    for url in WEB_ADDRESS.findall(text):
        for prefix in excluded:
            if under_url(url, prefix):
                raise AdviseError(f"{label} cites {url}, which is under the excluded {prefix}: do not use it")


def validate_references(text: str, claims: dict[str, set[str]], label: str) -> None:
    """Check that every [P1:C2] reference names a claim that exists."""
    for group in re.findall(r"\[(P\d+:C\d+(?:\s*,\s*P\d+:C\d+)*)\]", text):
        for position, claim in re.findall(r"(P\d+):(C\d+)", group):
            if claim not in claims.get(position, set()):
                raise AdviseError(f"{label} cites {position}:{claim}, which does not exist")


# Files and git


def read_json(path: Path) -> Any:
    """Read a JSON file that an earlier phase wrote."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise AdviseError(
            f"{path.name} does not exist: an earlier phase has not run"
        ) from error
    except json.JSONDecodeError as error:
        raise AdviseError(f"{path.name} is not valid JSON: {error}") from error


def write_json(path: Path, data: Any) -> None:
    """Write a JSON file in one step, so a stopped write leaves the previous file whole."""
    partial = path.with_name(f".{path.name}.partial")
    try:
        partial.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


def commit(root: Path, path: Path, message: str) -> None:
    """Commit one path and leave anything else the operator has staged alone.

    When git ignores the path, only files the operator already tracks are committed. Command output and logs are
    never committed.
    """
    git = ["git", "-C", str(root)]
    excluded = [f":(exclude,glob)**/{cc.COMMAND_OUTPUT}", ":(exclude,glob)**/.logs/**"]
    ignored = subprocess.run([*git, "check-ignore", "--no-index", "-q", "--", str(path)], check=False).returncode == 0
    tracked = subprocess.run([*git, "ls-files", "--", str(path)], check=True, capture_output=True, text=True).stdout
    if ignored and not tracked:
        print(f"not committed: git ignores {path}; to keep a file in history, add that file by name with git add -f")
        return
    subprocess.run([*git, "add", *(["-u"] if ignored else []), "--", str(path), *excluded], check=True)
    if subprocess.run(
        [*git, "diff", "--cached", "--quiet", "--", str(path), *excluded], check=False
    ).returncode:
        subprocess.run(
            [*git, "commit", "-q", "-m", message, "--", str(path), *excluded], check=True
        )


def commit_title(label: str, name: str) -> str:
    """Name the phase and the topic in a title of at most 80 characters."""
    title = f"Record {label} for {name}"
    return title if len(title) <= 80 else title[:79].rstrip("-") + "…"


def saved_sources(directory: Path) -> list[Path]:
    """The sources directory and the saved files that checks.json refers to, which a fresh clone lacks."""
    path = directory / "checks.json"
    if not path.is_file():
        return []
    results = read_json(path).get("results") or {}
    # Every check creates the directory, so its absence shows a clone even when no source was saved.
    return [directory / "sources"] + [
        directory / result["saved_as"]
        for result in results.values()
        if isinstance(result, dict) and isinstance(result.get("saved_as"), str)
    ]


def _outcomes(report: dict[str, Any]) -> dict[str, Any]:
    """What a check found, without the wording of errors and who approved each command."""
    return {
        name: {key: value for key, value in result.items() if key != "detail"}
        | {"command": {key: value for key, value in result["command"].items() if key != "approval"}}
        for name, result in report["results"].items()
    }


def _undecided(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Claims that were settled in the old report and that the new check could not reach or run."""
    found = []
    for name, result in new["results"].items():
        before = old["results"].get(name)
        if before is None:
            continue
        if result["evidence"] == "source-unreadable" != before["evidence"]:
            found.append(f"{name} (source unreadable)")
        if "exit_code" in before["command"] and "exit_code" not in result["command"]:
            found.append(f"{name} (command {result['command']['status']} without an exit status)")
    return found


def publish_evidence(copy: Path, folder: Path, changed: bool) -> None:
    """Move a finished check into its folder, so that a run stopped at any point here checks again."""
    # The old pages go first and in one step, because a missing sources directory is what starts this check.
    sources, discarded, partial = folder / "sources", folder / ".sources.old", folder / ".sources.partial"
    for leftover in (discarded, partial):
        shutil.rmtree(leftover, ignore_errors=True)
    if sources.is_dir():
        sources.replace(discarded)
        shutil.rmtree(discarded, ignore_errors=True)
    if (folder / "problems.json").is_file():
        found = cc.problems(cc.load_claims(copy / "claims.json"), read_json(copy / "checks.json"))
        write_json(folder / "problems.json", {"problems": found})
    if (copy / cc.COMMAND_OUTPUT).is_file():
        write_json(folder / cc.COMMAND_OUTPUT, read_json(copy / cc.COMMAND_OUTPUT))
    else:
        (folder / cc.COMMAND_OUTPUT).unlink(missing_ok=True)
    if changed:
        write_json(folder / "checks.json", read_json(copy / "checks.json"))
    try:
        shutil.copytree(copy / "sources", partial)
        partial.replace(sources)
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def make_packet(topic_dir: Path, target: Path) -> None:
    """Copy what a reviewer may see. The other review is not in the copy."""
    for name in PACKET:
        source = topic_dir / name
        if source.is_dir():
            shutil.copytree(source, target / name)
        elif source.is_file():
            shutil.copy2(source, target / name)
        else:
            raise AdviseError(f"{name} does not exist: an earlier phase has not run")


# Rendering


def _cell(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text)).replace("|", "\\|").strip()


def load_reviews(topic_dir: Path) -> dict[str, dict[str, Any]]:
    """Return every finding from both reviews, by identifier."""
    reviews = [read_json(topic_dir / f"review-{slot}.json") for slot in "ab"]
    return {
        finding["id"]: finding for review in reviews for finding in review["findings"]
    }


def load_responses(
    topic_dir: Path, findings: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Return the author's validated answer to every finding."""
    return validate_responses(read_json(topic_dir / "response.json"), set(findings))


QUOTE_NOTE = (
    "`quote-found` means the words are in the source. It does not mean they support the claim."
)


def evidence_table(directory: Path) -> list[str]:
    """Tabulate each claim with the result of its check."""
    claims = cc.load_claims(directory / "claims.json")
    checks = read_json(directory / "checks.json")
    if not claims:
        return ["No claims."]
    lines = [
        "| Claim | Confidence | Load-bearing | Quote | Command | Source | Date |",
        "|---|---|---|---|---|---|---|",
    ]
    for claim in claims:
        result, source = checks["results"][claim["id"]], claim.get("source") or {}
        cells = (
            f"{claim['id']}: {claim['text']}", claim["confidence"], "yes" if claim["load_bearing"] else "no",
            result["evidence"], result["command"]["status"], source.get("location", "-"), source.get("date", "-"),
        )  # fmt: skip
        lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
    return lines


def guessing_note(directories: list[Path]) -> list[str]:
    """Say first when most load-bearing claims are guesses or failed their check."""
    weak = total = 0
    for directory in directories:
        results = read_json(directory / "checks.json")["results"]
        for claim in cc.load_claims(directory / "claims.json"):
            if not claim["load_bearing"]:
                continue
            result = results.get(claim["id"]) or {}
            checked = result.get("evidence") == "quote-found" or (
                (result.get("command") or {}).get("status") == "passed"
            )
            total += 1
            weak += claim["confidence"] in WEAK_CONFIDENCE or not checked
    if not total or weak * 2 <= total:
        return []
    return [
        (
            f"**Most of this is guessing:** {weak} of {total} load-bearing claims are marked Guessing "
            "or Unsourced, or passed no check."
        ),
        "",
    ]


def render(topic_dir: Path) -> str:
    """Build the advisory. No model writes the evidence table or the dissent."""
    findings = load_reviews(topic_dir)
    responses = load_responses(topic_dir, findings)

    lines = [
        *guessing_note([topic_dir]),
        (topic_dir / "draft.md").read_text(encoding="utf-8").rstrip(),
        "",
        "## Evidence Check",
        "",
        QUOTE_NOTE,
        "",
        *evidence_table(topic_dir),
    ]

    upheld = []
    for slot in "ab":
        expected = {
            name
            for name, item in responses.items()
            if item["action"] == "refute" and name.startswith(slot.upper())
        }
        if expected:
            rebuttals = validate_rebuttals(
                read_json(topic_dir / f"rebuttal-{slot}.json"), expected
            )
            upheld += [
                (name, item)
                for name, item in sorted(rebuttals.items())
                if item["verdict"] == "uphold"
            ]
    lines += ["", "## Dissent", ""]
    if not upheld:
        lines.append("No reviewer upheld a finding that the author refuted.")
    for name, rebuttal in upheld:
        finding, response = findings[name], responses[name]
        lines += [
            f"### {name}", "",
            f"- **Finding:** {_cell(finding['finding'])} Evidence: {_cell(finding['evidence'])}",
            f"- **Consequence:** {_cell(finding['consequence'])}",
            f"- **Author:** {_cell(response['reason'])} Evidence: {_cell(response['evidence'])}",
            f"- **Reviewer:** {_cell(rebuttal['reason'])} Evidence: {_cell(rebuttal['evidence'])}", "",
        ]  # fmt: skip
    accepted = sum(item["action"] == "accept" for item in responses.values())
    lines += ["", "## Review Record", ""]
    lines.append(
        f"{len(findings)} findings, {accepted} accepted, {len(findings) - accepted} refuted, {len(upheld)} upheld."
    )
    return "\n".join(lines).rstrip() + "\n"


# Phases


def command_mode_note() -> str:
    """Say how approved commands will run, before the check starts."""
    if cc.sandbox_available():
        return "commands run without asking, in a bubblewrap sandbox: read-only files, no network, no environment"
    return "bubblewrap is not usable here, so each command asks for approval and runs as you without a sandbox"


def confirm_command(claim_id: str, argv: list[str]) -> bool:
    """Ask a person to approve one command. Without a terminal, refuse."""
    # JSON escapes control characters, so a command cannot redraw the terminal.
    print(
        f"\n{claim_id} proposes this command, written by a model:\n  {json.dumps(argv)}"
    )
    if not sys.stdin.isatty():
        print("  not run: there is no terminal to approve it from")
        return False
    return input("  Run it? Type yes to approve: ").strip().lower() == "yes"


class Flow:
    """Phases that resume where they stopped.

    A phase counts as complete only once the script has validated its output and
    recorded it in progress.json, so a file left by a failed session is not taken
    as done. A missing output reruns its phase and every later phase.
    """

    PHASES: tuple[str, ...] = ()
    LABELS: ClassVar[dict[str, str]] = {}

    def __init__(self, directory: Path, args: argparse.Namespace) -> None:
        self.dir = directory
        self.name = directory.name
        self.context = getattr(args, "context", None)
        self.args = args

    def outputs(self, phase: str) -> list[Path]:
        """Files whose presence shows that a recorded phase is still complete."""
        return []

    def stale(self, phase: str) -> list[Path]:
        """Files to remove before a phase reruns because an earlier one did."""
        return self.outputs(phase)

    def clear(self, phase: str) -> None:
        """Remove what an earlier run of this phase left, and record that it is gone."""
        for path in self.stale(phase):
            path.unlink(missing_ok=True)
        self.save_progress(cleanup=[name for name in self.progress().get("cleanup") or [] if name != phase])

    def progress(self) -> dict[str, Any]:
        """The recorded state of this directory."""
        path = self.dir / "progress.json"
        return read_json(path) if path.is_file() else {}

    def save_progress(self, **changes: Any) -> None:
        write_json(self.dir / "progress.json", self.progress() | changes)

    def completed(self) -> list[str]:
        """Phases recorded as complete, in order."""
        recorded = self.progress().get("completed") or []
        return [phase for phase in self.PHASES if phase in recorded]

    def mark(self, phase: str) -> None:
        """Record a phase as complete, and every later phase as not."""
        index = self.PHASES.index(phase)
        done = [name for name in self.completed() if self.PHASES.index(name) < index]
        self.save_progress(completed=[*done, phase])

    def pending(self) -> list[str]:
        """The first phase that is not complete, and every phase after it."""
        done = set(self.completed())
        for index, phase in enumerate(self.PHASES):
            if phase not in done or not all(path.exists() for path in self.outputs(phase)):
                return list(self.PHASES[index:])
        return []

    def claim_files(self) -> list[Path]:
        """The claims files this directory checks."""
        return [self.dir / "claims.json"]

    def remember_context(self) -> None:
        """Record the context directory, relative to the repository, or that the run had none."""
        if self.context:
            self.save_progress(context=os.path.relpath(self.context, ROOT))
        elif "context" not in self.progress():
            self.save_progress(context=None)

    def use_recorded_context(self) -> None:
        """Use the context an earlier run recorded when none was given."""
        recorded = self.progress().get("context")
        if not self.context and recorded:
            self.context = (ROOT / recorded).resolve()
            if not self.context.is_dir():
                raise AdviseError(f"the recorded context {recorded} does not exist: pass --context")
            print(f"using the recorded context {recorded}")

    def recall_context(self) -> None:
        """Use the recorded context when none was given, and stop if a check needs one."""
        self.use_recorded_context()
        if self.context:
            return
        progress = self.progress()
        # A run recorded as having no context ran its commands in a scratch directory, and can again.
        scratch = "context" in progress
        for path in self.claim_files():
            for claim in cc.load_claims(path):
                if (claim.get("source") or {}).get("type") == "file" or (claim.get("check") and not scratch):
                    raise AdviseError(
                        f"{claim['id']} in {path.relative_to(self.dir)} needs the context directory "
                        "it was checked with: pass --context"
                    )
        if scratch:
            print("check: this run had no context, so commands run in a scratch directory")

    def restore_evidence(self) -> None:
        """Check again where this copy lacks the sources, and redo finished phases only if the results differ."""
        pending = self.pending()
        kept = self.PHASES[: len(self.PHASES) - len(pending)]
        checked = [phase for phase in kept if phase in ("check", "recheck")]
        # A stopped revision can leave a draft and claims that nobody accepted, and the recheck covers the final ones.
        if not checked or pending[:1] in (["revise"], ["recheck"]):
            return
        folders = [
            path.parent for path in self.claim_files()
            if not all(saved.exists() for saved in saved_sources(path.parent))
        ]  # fmt: skip
        if not folders:
            return
        self.recall_context()
        print(f"check: this copy of {self.name} lacks the checked sources, so its evidence is checked again")
        print(f"check: {command_mode_note()}")
        with tempfile.TemporaryDirectory(prefix="advice-evidence-") as temporary:
            # Nothing in the topic changes until every result is known, so a stopped check starts over.
            fresh, changed, undecided = {}, [], []
            for number, folder in enumerate(folders):
                copy = Path(temporary) / str(number)
                copy.mkdir()
                shutil.copy2(folder / "claims.json", copy / "claims.json")
                old, new = read_json(folder / "checks.json"), cc.check_claims(copy, self.context, confirm_command)
                fresh[folder] = copy
                undecided += [f"{folder.name}: {line}" for line in _undecided(old, new)]
                if old.get("claims_sha256") != new["claims_sha256"] or _outcomes(old) != _outcomes(new):
                    changed.append(folder)
            if undecided:
                raise AdviseError(
                    f"the evidence could not be checked again: {', '.join(undecided)}. Nothing was changed. "
                    f"Try again, or run 'advise.py check {self.name}' to accept these results and keep the later phases"
                )
            if changed:
                index = self.PHASES.index(checked[-1]) + 1
                self.save_progress(completed=list(self.PHASES[:index]), cleanup=list(self.PHASES[index:]))
            elif pending:
                # Every session of a phase must read the same pages, so a half-finished phase starts over.
                self.save_progress(cleanup=[*{*(self.progress().get("cleanup") or []), pending[0]}])
            for folder, copy in fresh.items():
                publish_evidence(copy, folder, folder in changed)
        print("check: the results " + ("differ, so the later phases run again" if changed else "are the same"))

    def commit(self, label: str) -> None:
        if not self.args.no_commit:
            commit(ROOT, self.dir, commit_title(label, self.name))

    def all(self) -> None:
        """Run every phase that has not completed."""
        self.restore_evidence()
        pending = self.pending()
        if not pending:
            return
        self.use_recorded_context()
        self.remember_context()
        recorded = set(self.completed())
        # Partial work is kept only when no phase from here on was ever recorded as complete.
        resume = not recorded.intersection(pending)
        first = self.PHASES.index(pending[0])
        # Recorded, so that a run stopped between two phases still clears the later ones when it resumes.
        cleanup = {*(self.progress().get("cleanup") or []), *pending[1 if resume else 0:]}
        self.save_progress(
            completed=[name for name in self.completed() if self.PHASES.index(name) < first],
            cleanup=[name for name in pending if name in cleanup],
        )
        for phase in pending:
            if phase in cleanup:
                self.clear(phase)
            getattr(self, phase)()
            self.mark(phase)
            self.commit(self.LABELS[phase])


class Run(Flow):
    """The phases of one topic: a draft, two blind reviews, and one revision."""

    PHASES = ("draft", "check", "review", "revise", "recheck", "rebut", "finish")
    LABELS: ClassVar[dict[str, str]] = {
        "draft": "draft", "check": "evidence check", "review": "reviews", "revise": "revision",
        "recheck": "evidence check", "rebut": "rebuttals", "finish": "advisory",
    }  # fmt: skip
    FILES: ClassVar[dict[str, tuple[str, ...]]] = {
        "draft": ("draft.md", "claims.json"), "check": ("checks.json", "problems.json"),
        "review": ("review-a.json", "review-b.json"), "revise": ("response.json",),
        "recheck": ("checks.json", "problems.json"), "finish": ("ADVICE.md",),
    }  # fmt: skip

    def __init__(self, args: argparse.Namespace) -> None:
        super().__init__(ADVICE_DIR / args.topic, args)
        self.topic = args.topic

    def _has(self, *names: str) -> bool:
        return all((self.dir / name).is_file() for name in names)

    def _contested_slots(self) -> list[str]:
        path = self.dir / "response.json"
        if not path.is_file():
            return []
        responses = read_json(path).get("responses") or []
        return sorted(
            {
                item["id"][0].lower()
                for item in responses
                if isinstance(item, dict)
                and item.get("action") == "refute"
                and isinstance(item.get("id"), str)
                and item["id"][:1] in ("A", "B")
            }
        )

    def outputs(self, phase: str) -> list[Path]:
        if phase == "rebut":
            names = tuple(f"rebuttal-{slot}.json" for slot in self._contested_slots())
        else:
            names = self.FILES[phase]
        return [self.dir / name for name in names]

    def stale(self, phase: str) -> list[Path]:
        if phase == "rebut":
            return [self.dir / f"rebuttal-{slot}.json" for slot in "ab"]
        return self.outputs(phase)

    def _author(self, phase: str, files: tuple[str, ...], task: str) -> None:
        author = Participant("author", "claude", self.args.author_model)
        parts = [(ROOT / "roles/author.md").read_text(encoding="utf-8"), task]
        parts += [
            (ROOT / name).read_text(encoding="utf-8")
            for name in ("templates/ADVICE.md", "templates/CLAIMS.md")
        ]
        parts.append(
            (ROOT / "instructions/written_language_instructions.md").read_text(
                encoding="utf-8"
            )
        )
        command = author_command(
            author, self.dir, files, self.context, self.args.max_usd
        )
        run_agent(author, command, "\n\n".join(parts), self.dir, self.dir, phase)

    def draft(self) -> None:
        """Have the author write the draft and its claims."""
        criteria = self.dir / "CRITERIA.md"
        if not criteria.is_file():
            raise AdviseError(
                f"{criteria} does not exist: run 'advise.py new {self.topic}'"
            )
        if re.search(r"^REPLACE", criteria.read_text(encoding="utf-8"), re.MULTILINE):
            raise AdviseError(f"{criteria} still has lines that start with REPLACE")
        where = (
            f"The context directory is {self.context}. Read it; do not write to it."
            if self.context
            else ""
        )
        task = (
            f"Today is {dt.date.today()}. Task: the Draft section. {where}\n"
            f"Use at most {self.args.max_lookups} web searches and page fetches in total."
        )
        self._author("draft", ("draft.md", "claims.json"), task)
        validate_draft(self.dir)

    def check(self) -> None:
        """Check the evidence without a model."""
        print("check: fetching sources and looking for each quote")
        print(f"check: {command_mode_note()}")
        validate_draft(self.dir)
        report = cc.check_claims(self.dir, self.context, confirm_command)
        found = cc.problems(cc.load_claims(self.dir / "claims.json"), report)
        for line in found:
            print(f"  {line}")
        # A failed revision can edit claims.json, so the revision reads these and not a new comparison.
        write_json(self.dir / "problems.json", {"problems": found})

    def recheck(self) -> None:
        """Check the corrected claims."""
        self.check()

    def check_again(self) -> None:
        """Check the evidence on request, and bring a finished advisory up to date."""
        self.recall_context()
        self.check()
        if "finish" in self.completed() and self._has("ADVICE.md"):
            (self.dir / "ADVICE.md").write_text(render(self.dir), encoding="utf-8")
            print(f"  {self.dir / 'ADVICE.md'} now shows these results")
        self.commit("evidence check")

    def _reviewers(self) -> dict[str, Participant]:
        first = Participant("reviewer-a", "claude", self.args.author_model)
        interface, _, model = self.args.second_reviewer.partition(":")
        return {"a": first, "b": Participant("reviewer-b", interface, model)}

    def _ask_reviewer(
        self, slot: str, phase: str, task: str, extra: dict[str, Any] | None = None
    ) -> str:
        reviewer = self._reviewers()[slot]
        prompt = (
            (ROOT / "roles/reviewer.md").read_text(encoding="utf-8") + "\n\n" + task
        )
        with tempfile.TemporaryDirectory(prefix="advice-review-") as temporary:
            packet = Path(temporary)
            make_packet(self.dir, packet)
            for name, data in (extra or {}).items():
                write_json(packet / name, data)
            return run_agent(
                reviewer,
                reviewer_command(reviewer, prompt, self.args.max_usd),
                prompt,
                packet,
                self.dir,
                phase,
            ).text

    def review(self) -> None:
        """Have two reviewers read the same material, each alone."""
        if read_json(self.dir / "checks.json")["claims_sha256"] != cc.digest(
            self.dir / "claims.json"
        ):
            raise AdviseError(
                "claims.json changed after the evidence check: run the check again"
            )
        for slot in "ab":
            if self._has(f"review-{slot}.json"):
                continue
            text = self._ask_reviewer(slot, "review", "Task: the Findings section.")
            findings = validate_findings(extract_json(text, "findings"), slot)
            write_json(self.dir / f"review-{slot}.json", {"findings": findings})

    def revise(self) -> None:
        """Have the author answer each finding and correct the draft."""
        findings = load_reviews(self.dir)
        checked = read_json(self.dir / "problems.json")["problems"]
        if not findings and not checked:
            print("revise: nothing to answer")
            write_json(self.dir / "response.json", {"responses": []})
        else:
            task = (
                f"Today is {dt.date.today()}. Task: the Revision section. "
                f"Answer these findings: {', '.join(findings) or 'none'}.\n"
                f"Use at most {self.args.max_lookups} web searches and page fetches in total."
            )
            self._author("revise", ("draft.md", "claims.json", "response.json"), task)
        load_responses(self.dir, findings)
        validate_draft(self.dir)

    def rebut(self) -> None:
        """Let each reviewer answer the author's refusals once."""
        findings = load_reviews(self.dir)
        responses = load_responses(self.dir, findings)
        for slot in "ab":
            contested = [
                {"finding": findings[name], "author": item}
                for name, item in responses.items()
                if item["action"] == "refute" and name.startswith(slot.upper())
            ]
            if not contested or self._has(f"rebuttal-{slot}.json"):
                continue
            text = self._ask_reviewer(
                slot,
                "rebuttal",
                "Task: the Rebuttal section.",
                {"contested.json": contested},
            )
            data = extract_json(text, "rebuttals")
            validate_rebuttals(data, {item["finding"]["id"] for item in contested})
            write_json(
                self.dir / f"rebuttal-{slot}.json", {"rebuttals": data["rebuttals"]}
            )

    def finish(self) -> None:
        """Write the advisory and report the cost."""
        (self.dir / "ADVICE.md").write_text(render(self.dir), encoding="utf-8")
        print(
            f"\nAdvice: {self.dir / 'ADVICE.md'}\n{cost_summary(self.dir / 'state.tsv')}"
        )


def cost_summary(state: Path) -> str:
    """Total the recorded cost, with Copilot credits at GitHub's published rate."""
    with state.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    usd = sum(
        float(row["cost"])
        for row in rows
        if row["unit"] == "usd" and row["cost"] != "-"
    )
    credits = sum(
        float(row["cost"])
        for row in rows
        if row["unit"] == "ai-credit" and row["cost"] != "-"
    )
    missing = sum(row["cost"] == "-" for row in rows)
    total = usd + credits * USD_PER_AI_CREDIT
    text = f"Cost: {usd:.2f} USD and {credits:.2f} AI credits, about {total:.2f} USD in total"
    return text + (f". {missing} sessions reported no cost" if missing else "")


def new_topic(topic: str) -> None:
    """Create a topic directory with criteria for the operator to fill in."""
    directory = ADVICE_DIR / topic
    directory.mkdir(parents=True, exist_ok=True)
    criteria = directory / "CRITERIA.md"
    if criteria.exists():
        raise AdviseError(f"{criteria} already exists")
    shutil.copyfile(ROOT / "templates/CRITERIA.md", criteria)
    print(f"Fill in {criteria}, then run: ./advise.py run {topic}")


def question_slug(question: str) -> str:
    """Name a directory after the question: lower-case words joined by hyphens."""
    ascii_text = unicodedata.normalize("NFKD", question).encode("ascii", "ignore")
    words = re.findall(r"[a-z0-9]+", ascii_text.decode().lower())
    if not words:
        raise AdviseError("the question has no letters or digits to name its directory")
    slug = words[0][:64]
    for word in words[1:]:
        if len(slug) + 1 + len(word) > 64:
            break
        slug += "-" + word
    return slug


def family(model: str) -> str:
    """Guess a model's family from its name, or say that it is unknown."""
    name = model.lower().rsplit("/", 1)[-1]
    for label, prefixes in FAMILIES:
        if name.startswith(prefixes):
            return label
    return "unknown"


def panel_warnings(panel: list[str]) -> list[str]:
    """Say where the panel departs from three models of different families."""
    warnings = []
    if len(panel) != 3:
        warnings.append(f"the panel has {len(panel)} models; three are recommended")
    seen: dict[str, str] = {}
    for spec in panel:
        label = family(spec.partition(":")[2])
        if label == "unknown":
            warnings.append(f"cannot tell the family of {spec}")
        elif label in seen:
            warnings.append(f"{seen[label]} and {spec} look like the same family ({label})")
        else:
            seen[label] = spec
    return warnings


def format_frame(frame: dict[str, Any]) -> str:
    """Show the frame for a person to accept or edit."""
    lines = [f"Premise: {frame['premise']}"] if frame.get("premise") else []
    if frame.get("benchmarks"):
        lines.append(f"Benchmarks: {', '.join(frame['benchmarks'])}")
    lines.append("Sub-questions:")
    lines += [f"  {number}. {text}" for number, text in enumerate(frame["sub_questions"], 1)]
    if frame.get("predictions_deferred"):
        lines.append(f"Predictions: written after the positions, because {frame['predictions_deferred']}")
    if frame.get("forecast_skipped"):
        lines.append(f"Forecast: skipped, because {frame['forecast_skipped']}")
    return "\n".join(lines + format_predictions(frame["predictions"]))


def format_predictions(predictions: list[dict[str, Any]]) -> list[str]:
    """Show predictions for a person to accept or edit."""
    lines = ["Predictions:"] if predictions else []
    for item in predictions:
        lines += [
            f"  {item['id']}. {item['question']}",
            f"      resolves {item['date']} by {item['resolution_source']}",
            f"      comparison class: {item['comparison_class']}",
            *([f"      baseline: {item['baseline']}"] if item.get("baseline") else []),
        ]
    return lines


def open_editor(path: Path) -> None:
    """Open a file in the person's editor."""
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    subprocess.run([*shlex.split(editor), str(path)], check=False)


def accept_file(path: Path, what: str, check: Callable[[Any], Any], show: Callable[[Any], str]) -> None:
    """Show a file until a person accepts it. Without a terminal, stop."""
    while True:
        try:
            checked = check(read_json(path))
        except AdviseError as error:
            checked = None
            print(f"\n{path.name}: {error}")
        else:
            write_json(path, checked)
            print("\n" + show(checked))
        if not sys.stdin.isatty():
            raise AdviseError(
                f"the {what} needs a person to accept it: edit {path} if needed, "
                "then repeat the command in a terminal"
            )
        choice = input("Accept, edit, or quit? [a/e/q] ").strip().lower()
        if choice == "a" and checked:
            return
        if choice == "e":
            open_editor(path)
        elif choice == "q":
            raise AdviseError(f"the {what} was not accepted; {path} is kept for next time")


def accept_frame(path: Path, forecast: bool) -> None:
    """Show the frame until a person accepts it. Without a terminal, stop."""
    accept_file(path, "frame", lambda data: validate_frame(data, forecast, dt.date.today()), format_frame)


def accept_predictions(path: Path) -> None:
    """Show the predictions written after the positions until a person accepts them."""
    accept_file(
        path, "predictions",
        lambda data: {"predictions": validate_predictions(data.get("predictions") if isinstance(data, dict) else None,
                                                          dt.date.today())},
        lambda data: "\n".join(format_predictions(data["predictions"])),
    )  # fmt: skip


class Ask(Flow):
    """An open question: framed, answered alone, attacked once, answered once, and summarised."""

    PHASES = (
        "frame", "independent", "predictions", "estimate", "check", "disprove", "reply", "summary", "result"
    )
    LABELS: ClassVar[dict[str, str]] = {
        "frame": "accepted frame", "independent": "independent positions",
        "predictions": "accepted predictions", "estimate": "estimates",
        "check": "evidence check", "disprove": "disproof", "reply": "replies", "summary": "summary",
        "result": "result",
    }  # fmt: skip
    MEMBER_FILES: ClassVar[dict[str, tuple[str, ...]]] = {
        "independent": ("position.md", "claims.json", "initial.json"),
        "estimate": ("estimate.json",),
        "check": ("checks.json",),
        "disprove": ("disproof.json",),
        "reply": ("final.json",),
    }

    def __init__(
        self, directory: Path, settings: dict[str, Any], args: argparse.Namespace
    ) -> None:
        super().__init__(directory, args)
        self.question = settings["question"]
        self.output = settings["output"]
        self.specs = list(settings["panel"])
        self.panel = [
            Participant(f"p{number}", *spec.split(":", 1))
            for number, spec in enumerate(self.specs, 1)
        ]
        self.forecast = self.output in ("forecast", "both")
        self.excluded = list(settings.get("exclude_urls") or [])

    def deferred(self) -> bool:
        """Whether the frame left the predictions to be written after the positions."""
        return bool(self.forecast and read_json(self.dir / "frame.json").get("predictions_deferred"))

    def outputs(self, phase: str) -> list[Path]:
        if phase in ("predictions", "estimate") and not (self.dir / "frame.json").is_file():
            return []
        if phase in ("predictions", "estimate") and not self.deferred():
            return []
        if phase == "predictions":
            return [self.dir / "predictions.json"]
        if phase in self.MEMBER_FILES:
            return [
                self.dir / member.name / name
                for member in self.panel
                for name in self.MEMBER_FILES[phase]
            ]
        return [self.dir / {"frame": "frame.json", "summary": "summary.md", "result": "RESULT.md"}[phase]]

    def claim_files(self) -> list[Path]:
        return [self.dir / member.name / "claims.json" for member in self.panel]

    @staticmethod
    def label(member: Participant) -> str:
        return member.name.upper()

    def _frame(self) -> dict[str, Any]:
        """The frame, with the predictions written after the positions when the frame left them out."""
        frame = validate_frame(read_json(self.dir / "frame.json"), self.forecast)
        path = self.dir / "predictions.json"
        if frame["predictions_deferred"] and path.is_file():
            frame["predictions"] = validate_predictions(read_json(path).get("predictions"))
        return frame

    def _ids(self) -> list[str]:
        return [item["id"] for item in self._frame()["predictions"]]

    def _question_text(self) -> str:
        wanted = {
            "forecast": "a forecast: a probability for each prediction in frame.json, once it lists them",
            "suggestion": "a suggestion: what the reader should do",
            "both": "a forecast (a probability for each prediction in frame.json, once it lists them) "
                    "and a suggestion",
        }[self.output]
        return f"# Question\n\n{self.question}\n\n## Output\n\nThe reader wants {wanted}.\n"

    def _task(self, section: str, web: bool, extra: str = "") -> str:
        lines = [f"Today is {dt.date.today()}. Task: the {section} section. Output: {self.output}."]
        if self.context:
            lines.append(f"The context directory is {self.context}. Read it; do not write to it.")
        if web:
            lines.append(
                f"Use at most {self.args.max_lookups} web searches and page fetches in total."
            )
        if self.excluded:
            lines.append(
                "Do not open, search for or cite these addresses or anything under them; a reply that cites one is "
                f"refused: {', '.join(self.excluded)}."
            )
        if extra:
            lines.append(extra)
        return "\n".join(lines)

    def _session(
        self, member: Participant, phase: str, task: str, files: dict[str, Any], web: bool
    ) -> str:
        """Run one panel session in a fresh directory holding only the named files."""
        parts = [
            (ROOT / "roles/panel.md").read_text(encoding="utf-8"),
            task,
            (ROOT / "templates/CLAIMS.md").read_text(encoding="utf-8"),
            (ROOT / "instructions/written_language_instructions.md").read_text(encoding="utf-8"),
        ]
        prompt = "\n\n".join(parts)
        with tempfile.TemporaryDirectory(prefix="advice-panel-") as temporary:
            packet = Path(temporary)
            (packet / "QUESTION.md").write_text(self._question_text(), encoding="utf-8")
            for name, source in files.items():
                target = packet / name
                target.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(source, Path) and source.is_dir():
                    shutil.copytree(source, target)
                elif isinstance(source, Path):
                    shutil.copy2(source, target)
                elif isinstance(source, str):
                    target.write_text(source, encoding="utf-8")
                else:
                    write_json(target, source)
            command = panel_command(member, prompt, web, self.context, self.args.max_usd, self.excluded)
            return run_agent(member, command, prompt, packet, self.dir, phase).text

    def _reply(
        self, member: Participant, phase: str, task: str, files: dict[str, Any], web: bool,
        key: str, accept: Callable[[dict[str, Any]], T],
    ) -> T:  # fmt: skip
        """Run a session and accept its JSON, asking once without the web for a corrected reply."""
        text = self._session(member, phase, task, files, web)

        def checked(data: dict[str, Any]) -> T:
            refuse_excluded(json.dumps(data, ensure_ascii=False), self.excluded, member.name)
            return accept(data)

        try:
            return checked(extract_json(text, key))
        except (AdviseError, cc.ClaimError) as error:
            print(f"  {member.name}: the reply cannot be used ({error}); asking once for a corrected one")
            self._log_repair(member, phase, error)
            repair = (
                f"{task}\nYour previous reply could not be used: {error}. It is in previous-reply.txt. "
                "Reply again with the same content, corrected, as one valid JSON object. Do not research again."
            )
            text = self._session(
                member, f"{phase}-repair", repair, {**files, "previous-reply.txt": text}, False
            )
            return checked(extract_json(text, key))

    def _log_repair(self, member: Participant, phase: str, error: Exception) -> None:
        """Keep the error that made a reply unusable beside the repair session's own logs."""
        logs = self.dir / ".logs"
        logs.mkdir(mode=0o700, exist_ok=True)
        (logs / f"{phase}-repair-{member.name}.reason").write_text(f"{error}\n", encoding="utf-8")

    def frame(self) -> None:
        """Have the first model propose sub-questions and predictions, then ask a person."""
        path = self.dir / "frame.json"
        if not path.is_file():
            frame = self._reply(
                self.panel[0], "frame", self._task("Frame", web=True), {}, True, "sub_questions",
                lambda data: validate_frame(data, self.forecast, dt.date.today()),
            )  # fmt: skip
            write_json(path, frame)
        accept_frame(path, self.forecast)

    def independent(self) -> None:
        """Have each model research and answer alone."""
        frame, ids = self._frame(), self._ids()
        for member in self.panel:
            folder = self.dir / member.name
            if all((folder / name).is_file() for name in self.MEMBER_FILES["independent"]):
                continue
            initial = self._reply(
                member, "independent", self._task("Position", web=True), {"frame.json": frame},
                True, "position",
                lambda data, folder=folder: self._accept_position(
                    data, folder, ids, frame["benchmarks"], bool(INTERACTIVE.search(self.question))
                ),
            )  # fmt: skip
            write_json(folder / "initial.json", initial)

    @staticmethod
    def _accept_position(
        data: dict[str, Any], folder: Path, ids: list[str], benchmarks: list[str] | None = None,
        interactive: bool = False,
    ) -> dict[str, Any]:  # fmt: skip
        """Check a position and its claims, then write them. Nothing is written if the reply is refused."""
        position = _texts(data, ("position",), folder.name)["position"]
        probabilities = validate_probabilities(data, ids, folder.name)
        fields = [data.get(field) for field in ("settings", "interactions", "base_rates", "resolved")]
        with tempfile.TemporaryDirectory(prefix="advice-position-") as temporary:
            draft = Path(temporary)
            write_json(draft / "claims.json", {"claims": data.get("claims")})
            (draft / "position.md").write_text(position + "\n", encoding="utf-8")
            validate_draft(draft, "position.md", field_citations(fields))
            claims = cc.load_claims(draft / "claims.json")
        if not any(claim["load_bearing"] for claim in claims):
            raise AdviseError(f"{folder.name} marks no claim load-bearing, so nothing in it can be tested")
        by_id = {claim["id"]: claim for claim in claims}
        rates = validate_base_rates(data, ids, by_id, folder.name)
        resolved = validate_resolved(data, ids, by_id, folder.name)
        settings = validate_settings(data, benchmarks or [], by_id, folder.name)
        interactions = validate_interactions(data, by_id, folder.name, interactive)
        folder.mkdir(exist_ok=True)
        # The caller writes initial.json last, so a stop before that leaves the member unanswered.
        (folder / "initial.json").unlink(missing_ok=True)
        write_json(folder / "claims.json", {"claims": claims})
        (folder / "position.md").write_text(position + "\n", encoding="utf-8")
        return {
            "probabilities": probabilities, "base_rates": rates, "resolved": resolved, "settings": settings,
            "interactions": interactions,
        }  # fmt: skip

    def predictions(self) -> None:
        """When the frame left them out, have the first model write the predictions from the positions."""
        if not self.deferred():
            return
        path = self.dir / "predictions.json"
        if not path.is_file():
            files: dict[str, Any] = {"frame.json": self._frame()}
            for member in self.panel:
                folder, label = self.dir / member.name, self.label(member)
                files[f"positions/{label}/position.md"] = folder / "position.md"
                files[f"positions/{label}/claims.json"] = folder / "claims.json"
            found = self._reply(
                self.panel[0], "predictions", self._task("Predictions", web=True), files, True, "predictions",
                lambda data: validate_predictions(data.get("predictions"), dt.date.today()),
            )  # fmt: skip
            write_json(path, {"predictions": found})
        accept_predictions(path)

    def estimate(self) -> None:
        """When the predictions came after the positions, have each model estimate them alone."""
        if not self.deferred():
            return
        frame, ids = self._frame(), self._ids()
        for member in self.panel:
            folder = self.dir / member.name
            if (folder / "estimate.json").is_file():
                continue
            files = {
                "frame.json": frame, "position.md": folder / "position.md", "claims.json": folder / "claims.json",
            }  # fmt: skip
            task = self._task("Estimate", web=True, extra=f"Your own position is {self.label(member)}.")
            self._reply(
                member, "estimate", task, files, True, "probabilities",
                lambda data, folder=folder: self._accept_estimate(data, folder, ids),
            )  # fmt: skip

    @staticmethod
    def _accept_estimate(data: dict[str, Any], folder: Path, ids: list[str]) -> dict[str, Any]:
        """Add the claims behind an estimate to the position, then record it. Nothing is written if it fails."""
        added = data.get("claims") or []
        if not isinstance(added, list):
            raise AdviseError(f"{folder.name} claims must be a list of the new claims only, empty if none")
        known = cc.load_claims(folder / "claims.json")
        combined = [*known, *added]
        raw = json.dumps({"claims": combined}).encode("utf-8")
        by_id = {claim["id"]: claim for claim in cc._parse_claims(raw, "claims.json")}
        validate_programs(added, folder.name)
        result = {
            "probabilities": validate_probabilities(data, ids, folder.name),
            "base_rates": validate_base_rates(data, ids, by_id, folder.name),
            "resolved": validate_resolved(data, ids, by_id, folder.name),
        }
        write_json(folder / "claims.json", {"claims": combined})
        write_json(folder / "initial.json", read_json(folder / "initial.json") | result)
        write_json(folder / "estimate.json", result)
        return result

    def check(self) -> None:
        """Check every model's evidence without a model."""
        print(f"check: {command_mode_note()}")
        for member in self.panel:
            folder = self.dir / member.name
            print(f"check: {self.label(member)}: fetching sources and looking for each quote")
            report = cc.check_claims(folder, self.context, confirm_command)
            for line in cc.problems(cc.load_claims(folder / "claims.json"), report):
                print(f"  {line}")

    def check_again(self) -> None:
        """Check the evidence on request, and bring a finished result up to date."""
        self.recall_context()
        self.check()
        if "result" in self.completed() and (self.dir / "RESULT.md").is_file():
            (self.dir / "RESULT.md").write_text(self.render(), encoding="utf-8")
            print(f"  {self.dir / 'RESULT.md'} now shows these results")
        self.commit("evidence check")

    def resummarize(self) -> None:
        """Write the summary and the result again from the recorded replies, and nothing earlier."""
        self.restore_evidence()
        pending = self.pending()
        first = self.PHASES.index("summary")
        if pending and self.PHASES.index(pending[0]) < first:
            raise AdviseError(f"{self.name} stopped at its {pending[0]} phase: finish it with 'advise.py ask'")
        self.recall_context()
        self.save_progress(completed=list(self.PHASES[:first]), cleanup=list(self.PHASES[first:]))
        self.all()

    def _positions(self) -> tuple[dict[str, Any], dict[str, set[str]], dict[str, set[str]]]:
        """Collect every position for a packet, with its claim names and load-bearing claims."""
        files: dict[str, Any] = {"frame.json": self._frame()}
        claims: dict[str, set[str]] = {}
        bearing: dict[str, set[str]] = {}
        for member in self.panel:
            folder, label = self.dir / member.name, self.label(member)
            for name in ("position.md", "claims.json", "checks.json", "initial.json", "sources"):
                if (folder / name).exists():
                    files[f"positions/{label}/{name}"] = folder / name
            if read_json(folder / "checks.json")["claims_sha256"] != cc.digest(folder / "claims.json"):
                raise AdviseError(
                    f"{member.name}/claims.json changed after the evidence check: run 'advise.py check {self.name}'"
                )
            loaded = cc.load_claims(folder / "claims.json")
            claims[label] = {claim["id"] for claim in loaded}
            bearing[label] = {f"{label}:{claim['id']}" for claim in loaded if claim["load_bearing"]}
        return files, claims, bearing

    def _claim_checks(self) -> dict[str, tuple[bool, bool]]:
        """Each claim's label, with whether it is load-bearing and whether the check confirmed it."""
        found = {}
        for member in self.panel:
            label = self.label(member)
            results = read_json(self.dir / member.name / "checks.json")["results"]
            for claim in cc.load_claims(self.dir / member.name / "claims.json"):
                result = results.get(claim["id"]) or {}
                checked = result.get("evidence") == "quote-found" or result.get("command", {}).get("status") == "passed"
                found[f"{label}:{claim['id']}"] = (claim["load_bearing"], checked)
        return found

    def unverified_claims(self) -> set[str]:
        """Load-bearing claims whose quote the evidence check did not find and whose command did not pass."""
        return {name for name, (bearing, checked) in self._claim_checks().items() if bearing and not checked}

    def confirmed_claims(self) -> set[str]:
        """Claims, load-bearing or not, whose quote the evidence check found or whose command passed."""
        return {name for name, (_, checked) in self._claim_checks().items() if checked}

    def disprove(self) -> None:
        """Have each model try to disprove every load-bearing claim of the other positions."""
        files, claims, bearing = self._positions()
        unverified, confirmed = self.unverified_claims(), self.confirmed_claims()
        for member in self.panel:
            folder, own = self.dir / member.name, self.label(member)
            if (folder / "disproof.json").is_file():
                continue
            expected = set().union(*(names for label, names in bearing.items() if label != own))
            unchecked = sorted(expected & unverified)
            cannot_stand = (
                f" The evidence check confirmed none of {', '.join(unchecked)}: none of them may stand." if unchecked
                else ""
            )
            task = self._task(
                "Disprove", web=False,
                extra=f"Your own position is {own}. Attack each of: {', '.join(sorted(expected)) or 'none'}."
                f"{cannot_stand}",
            )  # fmt: skip
            challenges = self._reply(
                member, "disprove", task, files, False, "challenges",
                lambda data, member=member, expected=expected: validate_challenges(
                    data, expected, claims, member.name, unverified, confirmed
                ),
            )  # fmt: skip
            write_json(folder / "disproof.json", {"challenges": challenges})

    def disproofs_of(self, member: Participant) -> list[dict[str, str]]:
        """Every disproof another model made of this member's claims."""
        own = self.label(member) + ":"
        return [
            {"attacked_by": self.label(other), **item}
            for other in self.panel
            if other is not member
            for item in read_json(self.dir / other.name / "disproof.json")["challenges"]
            if item["verdict"] in ("disproved", "unsupported") and item["claim"].startswith(own)
        ]

    def base_rates_owed(self, member: Participant) -> dict[str, set[str]]:
        """The predictions where this model found no base rate and another model's count could be adopted."""
        mine = read_json(self.dir / member.name / "initial.json").get("base_rates") or {}
        owed: dict[str, set[str]] = {}
        for key, rate in mine.items():
            if "none_found" not in rate:
                continue
            for other in self.panel:
                theirs = (read_json(self.dir / other.name / "initial.json").get("base_rates") or {}).get(key, {})
                if other is not member and "events" in theirs:
                    owed.setdefault(key, set()).add(f"{self.label(other)}:{theirs['claim']}")
        return owed

    def failed_base_rate_claims(self, member: Participant) -> set[str]:
        """This model's claims that back one of its base rates and whose command failed the evidence check."""
        rates = read_json(self.dir / member.name / "initial.json").get("base_rates") or {}
        results = read_json(self.dir / member.name / "checks.json")["results"]
        return {
            rate["claim"] for rate in rates.values()
            if "claim" in rate and (results.get(rate["claim"]) or {}).get("command", {}).get("status") == "failed"
        }  # fmt: skip

    def reply(self) -> None:
        """Have every model read all positions and disproofs, answer its own, and give a final position."""
        files, claims, _ = self._positions()
        for member in self.panel:
            files[f"positions/{self.label(member)}/disproof.json"] = self.dir / member.name / "disproof.json"
        ids = self._ids()
        for member in self.panel:
            folder = self.dir / member.name
            if (folder / "final.json").is_file():
                continue
            disproofs = self.disproofs_of(member)
            expected = {item["claim"] for item in disproofs}
            answer = (
                f"Answer each of: {', '.join(sorted(expected))}." if expected
                else "No claim of yours was challenged; give an empty replies list."
            )
            owed = self.base_rates_owed(member)
            owing = (
                " Answer in base_rate_replies: "
                + "; ".join(f"{key}, adopt one of {', '.join(sorted(ids_))}" for key, ids_ in sorted(owed.items()))
                + "." if owed else " Give an empty base_rate_replies."
            )
            rates = read_json(folder / "initial.json").get("base_rates") or {}
            counted = {f"{self.label(member)}:{rate['claim']}" for rate in rates.values() if "claim" in rate}
            failed = self.failed_base_rate_claims(member)
            commands = (
                f" The commands of {', '.join(sorted(failed))} failed the evidence check, and they back your base "
                "rates: answer each in command_replies." if failed else " Give an empty command_replies."
            )
            cited = collections.Counter(
                f"{self.label(member)}:{item['claim']}"
                for item in read_json(folder / "initial.json").get("interactions") or []
            )
            restate = {claim: cited[claim] for claim in sorted(expected) if cited[claim]}
            restating = (
                " If you correct any of "
                + ", ".join(f"{claim} ({count} interactions)" for claim, count in restate.items())
                + ", re-state those interactions in that reply's interactions." if restate else ""
            )
            task = self._task(
                "Reply", web=True,
                extra=f"Your own position is {self.label(member)}. {answer}{owing}{commands}{restating}",
            )  # fmt: skip

            def accept(
                data: dict[str, Any], member=member, expected=expected, owed=owed, counted=counted, failed=failed,
                restate=restate,
            ) -> dict[str, Any]:
                replies = validate_replies(data, expected, claims, member.name, counted, restate)
                return {"replies": replies, **validate_final(data, ids, claims, member.name, owed, failed)}

            final = self._reply(
                member, "reply", task, {**files, "disproofs.json": disproofs}, True, "replies", accept
            )
            write_json(folder / "final.json", final)

    def summary(self) -> None:
        """Have a member other than the framer summarise the final positions and their evidence."""
        files: dict[str, Any] = {"frame.json": self._frame()}
        for member in self.panel:
            folder, label = self.dir / member.name, self.label(member)
            files[f"final/{label}.json"] = folder / "final.json"
            for name in ("claims.json", "checks.json", "disproof.json"):
                files[f"positions/{label}/{name}"] = folder / name
        final = {m.name: read_json(self.dir / m.name / "final.json") for m in self.panel}
        files["saved-source-checks.json"] = {"checks": saved_source_checks(self.dir, self.panel, final)}
        files["claim-status.json"] = claim_statuses(self.dir, self.panel, final)
        if self._frame()["benchmarks"]:
            initial = {m.name: read_json(self.dir / m.name / "initial.json") for m in self.panel}
            files["settings-coverage.json"] = {
                "settings": settings_coverage(self.panel, initial, files["claim-status.json"])
            }
        interactions = {
            self.label(m): current_interactions(m, read_json(path), final[m.name])
            for m in self.panel
            if (path := self.dir / m.name / "initial.json").is_file()
        }
        if any(interactions.values()):
            files["interactions.json"] = interactions
        task = self._task("Summary", web=False)
        reply = self._session(self.panel[1], "summary", task, files, web=False)
        skipped = bool(self._frame().get("forecast_skipped"))
        try:
            text = extract_summary(reply, skipped)
        except AdviseError as error:
            print(f"  {self.panel[1].name}: the summary cannot be used ({error}); asking once for a corrected one")
            self._log_repair(self.panel[1], "summary", error)
            repair = (
                f"{task}\nYour previous summary could not be used: {error}. It is in previous-reply.txt. "
                "Write it again, corrected, between <summary> and </summary>. Do not research again."
            )
            text = extract_summary(
                self._session(self.panel[1], "summary-repair", repair, {**files, "previous-reply.txt": reply}, False),
                skipped,
            )
        (self.dir / "summary.md").write_text(text + "\n", encoding="utf-8")

    def render(self) -> str:
        """Build the result. No model writes the figures, the evidence, or the dissent."""
        frame = self._frame()
        initial = {m.name: read_json(self.dir / m.name / "initial.json") for m in self.panel}
        final = {m.name: read_json(self.dir / m.name / "final.json") for m in self.panel}
        premise = [f"**Premise:** {frame['premise']}", ""] if frame.get("premise") else []
        lines = [
            f"# {self.question}", "",
            *guessing_note([self.dir / member.name for member in self.panel]), *premise,
            f"Output: {self.output}. Panel: {', '.join(self.specs)}. Written {dt.date.today()}.", "",
            (self.dir / "summary.md").read_text(encoding="utf-8").rstrip(), "",
        ]  # fmt: skip
        status = claim_statuses(self.dir, self.panel, final)
        if frame.get("forecast_skipped"):
            lines += [f"**No forecast:** {frame['forecast_skipped']}", ""]
        if frame["predictions"]:
            commands = failed_commands(self.dir, self.panel, final, initial)
            lines += render_predictions(
                frame["predictions"], self.panel, self.specs, initial, final, status, commands
            )
        if frame["benchmarks"]:
            lines += render_settings(frame["benchmarks"], settings_coverage(self.panel, initial, status))
        lines += render_interactions(self.panel, initial, status, final)
        lines += render_disproof(self.dir, self.panel, final)
        lines += ["## Unresolved Disagreement", ""]
        for member, spec in zip(self.panel, self.specs):
            item = final[member.name]
            lines += [f"### {self.label(member)}: {spec}", ""]
            lines += [f"> {line}" for line in (item["unresolved"] or "None stated.").splitlines()]
            lines += ["", f"**What changed its mind:** {_cell(item['changed'])}", ""]
        lines += ["## Evidence Check", "", QUOTE_NOTE, ""]
        for member, spec in zip(self.panel, self.specs):
            lines += [f"### {self.label(member)}: {spec}", "", *evidence_table(self.dir / member.name), ""]
        return "\n".join(lines).rstrip() + "\n"

    def result(self) -> None:
        """Write the result and report the cost."""
        (self.dir / "RESULT.md").write_text(self.render(), encoding="utf-8")
        print(f"\nResult: {self.dir / 'RESULT.md'}\n{cost_summary(self.dir / 'state.tsv')}")


def extract_summary(reply: str, forecast_skipped: bool = False) -> str:
    """Take the summary from between its tags, so that narration around it never reaches the result."""
    found = re.findall(r"<summary>(.*?)</summary>", reply, flags=re.DOTALL)
    if len(found) != 1:
        raise AdviseError("the reply must hold exactly one <summary>...</summary> block")
    text = found[0].strip()
    if not text:
        raise AdviseError("the summary is empty")
    if text.startswith(("{", "```json")):
        raise AdviseError("the summary is JSON, and it must be Markdown")
    if forecast_skipped and re.search(r"^##\s+Forecast\b", text, flags=re.MULTILINE):
        raise AdviseError("the frame skipped the forecast, so the summary has no ## Forecast section")
    return text


def quoted_evidence(evidence: str, directory: Path) -> list[str]:
    """Show what each cited claim or saved source says, and what the evidence check found."""
    lines = []
    for position, claim_id in REFERENCE.findall(evidence):
        folder = directory / position.lower()
        claims = {claim["id"]: claim for claim in cc.load_claims(folder / "claims.json")}
        claim = claims.get(claim_id)
        if claim is None:
            lines.append(f"  - {position}:{claim_id}: no such claim")
            continue
        result = read_json(folder / "checks.json")["results"].get(claim_id) or {}
        quote = (claim.get("source") or {}).get("quote")
        command = (result.get("command") or {}).get("status", "none")
        status = f"{result.get('evidence', 'not checked')}, command {command}"
        lines.append(f"  - {position}:{claim_id} ({claim['confidence']}, {status}): {_cell(claim['text'])}")
        if quote:
            lines.append(f"    > {_cell(quote)}")
    for position, name, plain, curly in SAVED_SOURCE.findall(evidence):
        status = saved_source_status(directory, position, name, plain or curly)
        lines.append(f"  - positions/{position}/sources/{name} ({status})")
    for url, plain, curly in URL_QUOTE.findall(evidence):
        lines.append(f"  - {url} ({url_quote_status(url, plain or curly)})")
    return lines or ["  - No checked claim or saved source cited: model judgement."]


_PAGES: dict[str, str | None] = {}


def url_quote_status(url: str, quote: str) -> str:
    """Fetch a page a model cited in its reply and look its quoted words up, as the evidence check does."""
    if url not in _PAGES:
        try:
            _PAGES[url] = cc.fetch_url(url)
        except cc.SourceError:
            _PAGES[url] = None
    text = _PAGES[url]
    return "source-unreadable" if text is None else cc.quote_status(quote, text, allow_short=True)


def saved_source_status(directory: Path, position: str, name: str, quote: str) -> str:
    """Look up quoted words in a saved source, and say what was found."""
    source = directory / position.lower() / "sources" / name
    if not source.is_file():
        return "no such saved source"
    if not quote:
        return "no quoted words to look for"
    return cc.quote_status(quote, source.read_text(encoding="utf-8", errors="replace"), allow_short=True)


def saved_source_checks(directory: Path, panel: list[Participant], final: dict[str, dict[str, Any]]) -> list[dict]:
    """The check result of each saved source quoted in a disproof or a defence."""
    found = []
    for member in panel:
        challenges = read_json(directory / member.name / "disproof.json")["challenges"]
        cited = [
            ("disproof", Ask.label(member), item["claim"], item["evidence"])
            for item in challenges
            if item["verdict"] == "disproved"
        ]
        owner = Ask.label(member)
        cited += [
            ("defence", owner, item["claim"], item["evidence"])
            for item in final[member.name]["replies"]
            if item["verdict"] == "defend"
        ]
        for kind, by, claim, evidence in cited:
            for position, name, plain, curly in SAVED_SOURCE.findall(evidence):
                quote = plain or curly
                found.append({
                    "kind": kind, "by": by, "about": claim, "source": f"positions/{position}/sources/{name}",
                    "quote": quote, "status": saved_source_status(directory, position, name, quote),
                })  # fmt: skip
            for url, plain, curly in URL_QUOTE.findall(evidence):
                quote = plain or curly
                found.append({
                    "kind": kind, "by": by, "about": claim, "source": url, "quote": quote,
                    "status": url_quote_status(url, quote),
                })  # fmt: skip
    return found


def settings_coverage(
    panel: list[Participant], initial: dict[str, dict[str, Any]], claim_status: dict[str, dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Merge the settings the models proposed: for each benchmark, who says required or not, and on what claim.

    A report whose claim was withdrawn is never cited: it becomes an unknown report that says its claim was
    withdrawn. A corrected claim keeps its report. Each value of a setting has its own row, and see_also names the
    setting's other rows. A row is beyond a benchmark only when every report on the setting, at any value, says so.
    maybe_held_by cites the claims that the collection sets the setting, when no value shows whether it is this row's.
    """
    merged: dict[str, dict[str, dict[str, Any]]] = {}
    proposers: dict[tuple[str, str], set[str]] = {}

    def withdrawn(member: Participant, claim: Any) -> bool:
        return (claim_status or {}).get(f"{Ask.label(member)}:{claim}", {}).get("status") == "withdrawn"

    named = [_name_and_value(item) for member in panel for item in initial[member.name].get("settings") or []]
    valued = [(name, value) for name, value in named if value]
    for member in panel:
        by = Ask.label(member)
        for item in initial[member.name].get("settings") or []:
            shown_name, shown_value = _without_value_in_name(*_name_and_value(item), valued)
            name, value = shown_name.casefold(), shown_value.casefold()
            shown = f"{shown_name}={shown_value}" if shown_value else shown_name
            row = merged.setdefault(name, {}).setdefault(
                value,
                {"name": shown, "coverage": {}, "held_by": [], "interactions": [], "defaults": []},
            )
            if item.get("held") != "yes":
                proposers.setdefault((name, value), set()).add(by)
            if item.get("held") == "yes" and not withdrawn(member, item["held_claim"]):
                row["held_by"].append(f"{by}:{item['held_claim']}")
            if item.get("interaction_claim"):
                gone = withdrawn(member, item["interaction_claim"])
                cited = {"claim_withdrawn": True} if gone else {"claim": item["interaction_claim"]}
                row["interactions"].append({"by": by, **cited})
            default = item.get("distribution_default")
            if default:
                gone = default.get("claim") and withdrawn(member, default["claim"])
                row["defaults"].append(
                    {"by": by, **({"status": "unknown", "claim_withdrawn": True} if gone else default)}
                )
            for benchmark, entry in item["coverage"].items():
                report = {"by": by, **entry}
                if entry.get("claim") and withdrawn(member, entry["claim"]):
                    report = {"by": by, "status": "unknown", "claim_withdrawn": True}
                row["coverage"].setdefault(benchmark, []).append(report)
    for name, rows in merged.items():
        for value, row in rows.items():
            others = {other: found for other, found in rows.items() if other != value}
            unclear = [] if row["held_by"] else [found for other, found in others.items() if not (value and other)]
            row.update(
                disputed=False, partly_checked=False, may_be_called_beyond=[], beyond_on_mapping_only=[],
                see_also=[found["name"] for found in others.values()],
                maybe_held_by=[claim for found in unclear for claim in found["held_by"]],
            )  # fmt: skip
            for other, found in others.items():
                pairs = itertools.product(proposers.get((name, value), ()), proposers.get((name, other), ()))
                values_differ = bool(value and other)
                row["disputed"] = (
                    row["disputed"] or (values_differ and any(one != two for one, two in pairs))
                    or _coverage_conflicts(row["coverage"], found["coverage"], values_differ)
                )  # fmt: skip
            for benchmark, reports in row["coverage"].items():
                row["disputed"] = row["disputed"] or {"required", "not_required"} <= {
                    report["status"] for report in reports
                }
                statuses = {
                    report["status"] for found in rows.values() for report in found["coverage"].get(benchmark, [])
                }
                row["partly_checked"] = row["partly_checked"] or ("unknown" in statuses and len(statuses) > 1)
                if statuses == {"not_required"}:
                    row["may_be_called_beyond"].append(benchmark)
                    if all(report.get("evidence") == "mapping" for report in reports):
                        row["beyond_on_mapping_only"].append(benchmark)
    return [row for rows in merged.values() for row in rows.values()]


def _coverage_conflicts(
    one: dict[str, list[dict[str, Any]]], two: dict[str, list[dict[str, Any]]], values_differ: bool
) -> bool:
    """Whether two models contradict each other on a benchmark: it requires two values, or requires it and does not."""
    conflict = {"required"} if values_differ else {"required", "not_required"}
    return any(
        first["by"] != second["by"] and {first["status"], second["status"]} == conflict
        for benchmark in one.keys() & two.keys() for first in one[benchmark] for second in two[benchmark]
    )  # fmt: skip


def _report_text(report: dict[str, Any]) -> str:
    """One model's coverage report, with its claim, the edition checked, and whether the evidence is a mapping."""
    if report.get("claim_withdrawn"):
        return f"unknown per {report['by']} (its claim was withdrawn)"
    text = f"{report['status'].replace('_', ' ')} per {report['by']}"
    if "claim" in report:
        mapping = ", mapping evidence" if report.get("evidence") == "mapping" else ""
        text += f":{report['claim']} ({_cell(report['version'])}{mapping})"
    return text


def _default_text(item: dict[str, Any]) -> str:
    if item.get("claim_withdrawn"):
        return f"{item['by']}: unknown (its claim was withdrawn)"
    detail = f", {_cell(item['detail'])} ({item['claim']})" if item.get("claim") else ""
    return f"{item['by']}: {item['status']}{detail}"


def interaction_key(name: str) -> str:
    """A setting's name without a leading file name and with conf.all.x, conf.default.x and conf.*.x as one."""
    name = re.sub(r"^\S+\.conf\s+", "", setting_name(name))
    return re.sub(r"\.conf\.(?:all|default|\*|\{[^}]*\})\.", ".conf.*.", name)


def _same_group(first: set[str], second: set[str]) -> bool:
    shared = len(first & second)
    return shared >= 2 and 2 * shared >= min(len(first), len(second))


def merge_interactions(rows: list[tuple[str, dict[str, Any], str]]) -> list[list[tuple[str, dict[str, Any], str]]]:
    """Group rows from different positions that name mostly the same settings; one position's rows stay apart."""
    groups: list[tuple[set[str], set[str], list[tuple[str, dict[str, Any], str]]]] = []
    for row in rows:
        label, item, _ = row
        keys = {interaction_key(name) for name in item["settings"]}
        for group_keys, labels, members in groups:
            if label not in labels and _same_group(keys, group_keys):
                group_keys |= keys
                labels.add(label)
                members.append(row)
                break
        else:
            groups.append((keys, {label}, [row]))
    return [members for _, _, members in groups]


def _interaction_row(members: list[tuple[str, dict[str, Any], str]]) -> str:
    settings: dict[str, str] = {}
    for _, item, _ in members:
        for name in item["settings"]:
            settings.setdefault(name.casefold(), name)
    if len(members) == 1:
        precedence, effect = members[0][1].get("precedence", ""), members[0][1]["effect"]
    else:
        precedence = " ".join(f"{label}: {item.get('precedence', '')}" for label, item, _ in members)
        effects = [item["effect"] for _, item, _ in members]
        effect = effects[0] if len(set(effects)) == 1 else ", ".join(
            f"{item['effect']} ({label})" for label, item, _ in members
        )
    cells = (
        members[0][1].get("mechanism", ""), ", ".join(settings.values()), precedence, effect,
        ", ".join(cited for _, _, cited in members),
    )  # fmt: skip
    return "| " + " | ".join(_cell(cell) for cell in cells) + " |"


def current_interactions(
    member: Participant, initial: dict[str, Any], final: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """A position's interactions, with those its author re-stated when correcting their claim replaced."""
    label = Ask.label(member)
    restated = {
        reply["claim"]: iter(reply["interactions"])
        for reply in (final or {}).get("replies") or []
        if reply.get("interactions")
    }
    found = []
    for item in initial.get("interactions") or []:
        row = next(restated.get(f"{label}:{item['claim']}", iter(())), None)
        found.append({**row, "claim": item["claim"], "restated": True} if row else item)
    return found


def render_interactions(
    panel: list[Participant], initial: dict[str, dict[str, Any]], status: dict[str, dict[str, Any]],
    final: dict[str, dict[str, Any]] | None = None,
) -> list[str]:
    """List the groups of settings the models checked, one row for a group two positions both checked."""
    rows = []
    for member in panel:
        label = Ask.label(member)
        for item in current_interactions(member, initial[member.name], (final or {}).get(member.name)):
            cited = f"{label}:{item['claim']}"
            state = status.get(cited, {}).get("status")
            if state == "withdrawn":
                continue
            notes = [state] if state else []
            notes += ["re-stated"] if item.get("restated") else []
            rows.append((label, item, cited + (f" ({', '.join(notes)})" if notes else "")))
    if not rows:
        return []
    return [
        "## Interactions Checked", "",
        ("Each group of settings that share a mechanism, which one takes precedence, and what the group does. "
        "`none` means the model looked and found no interaction. A group two positions both checked is one row "
        "that cites both; where they differ, each precedence and effect is labelled. A row marked re-stated is "
        "its author's own wording after correcting the claim."), "",
        "| Mechanism | Settings | Precedence | Effect | Claim |", "|---|---|---|---|---|",
        *(_interaction_row(group) for group in merge_interactions(rows)), "",
    ]  # fmt: skip


def render_settings(benchmarks: list[str], rows: list[dict[str, Any]]) -> list[str]:
    """Tabulate each proposed setting against each benchmark: required, not required, or unknown, with the claim."""
    lines = [
        "## Benchmark Coverage", "",
        ("A setting any model shows as required is not beyond that benchmark. Each report cites the model's own "
        "claim and the edition it checked; the claim is in the evidence check. Mapping evidence is a "
        "ComplianceAsCode control file, not the benchmark's own text. A report whose claim was withdrawn counts "
        "as unknown and cites nothing. The distribution default is what the distribution's own kernel does "
        "before the collection sets anything."), "",
        "| Setting | " + " | ".join(_cell(name) for name in benchmarks) + " | Distribution default | Interaction "
        "with the collection's settings | Disputed |",
        "|---|" + "---|" * (len(benchmarks) + 3),
    ]  # fmt: skip
    held = [row for row in rows if row["held_by"]]
    rows = [row for row in rows if not row["held_by"] or row["see_also"]]
    for row in rows:
        cells = [
            "; ".join(_report_text(report) for report in row["coverage"].get(benchmark, [])) or "not reported"
            for benchmark in benchmarks
        ]
        defaults = "; ".join(_default_text(item) for item in row["defaults"]) or "not reported"
        interactions = "; ".join(
            f"{item['by']}: claim withdrawn" if item.get("claim_withdrawn") else f"{item['by']}:{item['claim']}"
            for item in row["interactions"]
        ) or "not reported"
        flag = "yes" if row["disputed"] else "one position has not checked" if row["partly_checked"] else "no"
        notes = [
            f"{words} {', '.join(row[key])}"
            for key, words in (
                ("held_by", "already set:"), ("maybe_held_by", "may already be set:"), ("see_also", "see also"),
            )
            if row[key]
        ]  # fmt: skip
        name = row["name"] + (f" ({'; '.join(notes)})" if notes else "")
        lines.append(f"| {_cell(name)} | " + " | ".join(cells) + f" | {defaults} | {interactions} | {flag} |")
    lines.append("")
    if held:
        lines += [
            ("Settings the collection already sets are not candidates; they are listed so that no forecast "
            "or suggestion treats them as new. The table has one only when a model also named it differently:"), "",
            *(f"- {_cell(row['name'])} ({', '.join(row['held_by'])})" for row in held), "",
        ]  # fmt: skip
    return lines


def quote_statuses(evidence: str, directory: Path) -> list[str]:
    """What the check found for each page or saved source the evidence quotes."""
    found = [url_quote_status(url, plain or curly) for url, plain, curly in URL_QUOTE.findall(evidence)]
    found += [
        saved_source_status(directory, position, name, plain or curly)
        for position, name, plain, curly in SAVED_SOURCE.findall(evidence)
    ]
    return found


def defence_found(evidence: str, directory: Path) -> bool:
    """Whether a defence quotes at least one page or saved source, and the check found every quote it gives."""
    found = quote_statuses(evidence, directory)
    return bool(found) and all(status in ("quote-found", "short-quote-found") for status in found)


def quote_not_found(evidence: str, directory: Path) -> bool:
    """Whether the evidence quotes a page or saved source in words the check did not find there."""
    return any(status not in ("quote-found", "short-quote-found") for status in quote_statuses(evidence, directory))


def counted_verdict(item: dict[str, Any], directory: Path) -> str:
    """A disproof that rests on a quote the check did not find counts only as unsupported."""
    if item["verdict"] == "disproved" and quote_not_found(item["evidence"], directory):
        return "unsupported"
    return item["verdict"]


UNFOUND_QUOTE_CHECK = "Find the words this disproof quotes in the source it cites; the evidence check did not."


def failed_commands(
    directory: Path, panel: list[Participant], final: dict[str, dict[str, Any]], initial: dict[str, dict[str, Any]]
) -> dict[str, str | None]:
    """Each base-rate claim whose command failed the evidence check, with its author's explanation or None."""
    found: dict[str, str | None] = {}
    for member in panel:
        results = read_json(directory / member.name / "checks.json")["results"]
        answers = final[member.name].get("command_replies") or {}
        for rate in (initial[member.name].get("base_rates") or {}).values():
            claim = rate.get("claim")
            if claim and (results.get(claim) or {}).get("command", {}).get("status") == "failed":
                found[f"{Ask.label(member)}:{claim}"] = (answers.get(claim) or {}).get("explained")
    return found


def claim_statuses(
    directory: Path, panel: list[Participant], final: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """What became of each attacked claim; a claim nobody attacked is absent.

    withdrawn: disproved and its author conceded, so it carries no weight.
    corrected: the author gave the claim's new text, after a disproof or a finding that it is unsupported; it
        keeps its weight with that text.
    contested: disproved, and defended or not answered.
    defended: only found unsupported, and its author answered with quotes the check found.
    open: only found unsupported and not corrected or defended with found quotes; the check that would settle it
        is listed.
    """
    owner = {Ask.label(member): member.name for member in panel}
    attacks: dict[str, list[dict[str, Any]]] = {}
    for member in panel:
        for item in read_json(directory / member.name / "disproof.json")["challenges"]:
            if item["verdict"] != "stands":
                counted = counted_verdict(item, directory)
                attacks.setdefault(item["claim"], []).append(
                    {"by": Ask.label(member), **item, "counted": counted}
                )
    found: dict[str, dict[str, Any]] = {}
    for claim, items in attacks.items():
        replies = final[owner[claim.split(":")[0]]]["replies"]
        reply = next((reply for reply in replies if reply["claim"] == claim), None)
        answer = reply["verdict"] if reply else None
        if any(item["counted"] == "disproved" for item in items):
            status = {"concede": "withdrawn", "correct": "corrected"}.get(answer, "contested")
        elif answer == "correct":
            status = "corrected"
        elif answer == "defend" and defence_found(reply["evidence"], directory):
            status = "defended"
        else:
            status = "open"
        found[claim] = {
            "status": status,
            "reply": answer,
            **({"corrected_text": reply["corrected"]} if answer == "correct" else {}),
            **({"corrected_count": reply["count"]} if reply and reply.get("count") else {}),
            "disproved_by": [item["by"] for item in items if item["counted"] == "disproved"],
            "unsupported_by": [item["by"] for item in items if item["counted"] == "unsupported"],
            "checks_that_would_settle_it": [
                item.get("check") or UNFOUND_QUOTE_CHECK for item in items if item["counted"] == "unsupported"
            ],
        }
    return found


def render_disproof(
    directory: Path, panel: list[Participant], final: dict[str, dict[str, Any]]
) -> list[str]:
    """List every challenge and its reply, with the evidence each side quotes and what the check found."""
    owner = {Ask.label(member): member.name for member in panel}
    total = disproved = unsupported = conceded = 0
    entries: list[str] = []
    for member in panel:
        for item in read_json(directory / member.name / "disproof.json")["challenges"]:
            total += 1
            if item["verdict"] == "stands":
                continue
            replies = final[owner[item["claim"].split(":")[0]]]["replies"]
            answer = next((reply for reply in replies if reply["claim"] == item["claim"]), None)
            counted = counted_verdict(item, directory)
            if counted == "disproved":
                disproved += 1
                conceded += bool(answer and answer["verdict"] == "concede")
                entries += [
                    f"### {item['claim']}, disproved by {Ask.label(member)}", "",
                    f"- **Because:** {_cell(item['because'])}",
                    f"- **Instead:** {_cell(item['instead'])}",
                    f"- **Risk:** {_cell(item['risk'])}",
                    f"- **Evidence:** {_cell(item['evidence'])}",
                    *quoted_evidence(item["evidence"], directory),
                ]  # fmt: skip
            elif item["verdict"] == "disproved":
                unsupported += 1
                entries += [
                    f"### {item['claim']}, disproved by {Ask.label(member)}, counted as unsupported", "",
                    f"- **Because:** {_cell(item['because'])}",
                    f"- **Instead:** {_cell(item['instead'])}",
                    f"- **Risk:** {_cell(item['risk'])}",
                    f"- **Evidence:** {_cell(item['evidence'])}",
                    *quoted_evidence(item["evidence"], directory),
                    f"- **Check that would settle it:** {UNFOUND_QUOTE_CHECK}",
                ]  # fmt: skip
            else:
                unsupported += 1
                entries += [
                    f"### {item['claim']}, unsupported per {Ask.label(member)}", "",
                    f"- **Because:** {_cell(item['because'])}",
                    f"- **Check that would settle it:** {_cell(item['check'])}",
                ]  # fmt: skip
            if answer is None:
                entries.append("- **Reply:** none")
            else:
                entries.append(f"- **Reply ({answer['verdict']}):** {_cell(answer['reason'])}")
                if answer["verdict"] == "correct":
                    entries.append(f"- **Corrected claim:** {_cell(answer['corrected'])}")
                if answer["verdict"] == "defend":
                    entries += [
                        f"- **Reply evidence:** {_cell(answer['evidence'])}",
                        *quoted_evidence(answer["evidence"], directory),
                    ]
            entries.append("")
    return [
        "## Disproof", "",
        (f"{disproved} of {total} attempts to disprove a load-bearing claim succeeded in the attacker's view, "
        "with every quote it cites found by the evidence check; "
        f"the claim's author conceded {conceded}. {unsupported} found only that the cited source does not "
        "establish the claim: such a claim stays open, and the check that would settle it is listed, unless "
        "its author corrected it or defended it with quotes the check found. "
        "Each piece of evidence is shown with what the evidence check found; agreement between models is "
        "not evidence."),
        "", *entries,
    ]  # fmt: skip


def _spread(values: list[float]) -> str:
    return f"{statistics.median(values):.2f} ({min(values):.2f} to {max(values):.2f})"


def _figures(panel: list[Participant], values: list[float]) -> str:
    """With two models both numbers are shown, because a median of two hides the disagreement."""
    if len(panel) == 2:
        return ", ".join(f"{Ask.label(m)} {value:.2f}" for m, value in zip(panel, values))
    return _spread(values)


def base_rate_text(
    member: Participant, key: str, initial: dict[str, dict[str, Any]], final: dict[str, dict[str, Any]],
    status: dict[str, dict[str, Any]], commands: dict[str, str | None] | None = None,
) -> str:
    """One model's base rate as a count, with its claim and the claim's state, or why it has none.

    A corrected count replaces the first one. A count whose command failed is blocked until it is explained.
    """
    rate = initial[member.name]["base_rates"][key]
    commands = commands or {}
    if "events" in rate:
        cited = f"{Ask.label(member)}:{rate['claim']}"
        if cited in commands and commands[cited] is None:
            return f"blocked: the command of {cited} failed and was not explained"
        info = status.get(cited, {})
        events, total = rate["events"], rate["of"]
        notes = [info["status"]] if info.get("status") else []
        new = info.get("corrected_count")
        if new and (new["events"], new["of"]) != (events, total):
            notes = [f"corrected from {events} of {total}"]
            events, total = new["events"], new["of"]
        if cited in commands:
            notes.append("command failed, explained")
        return f"{events} of {total} ({cited}{', ' + ', '.join(notes) if notes else ''})"
    reply = (final[member.name].get("base_rate_replies") or {}).get(key, {})
    if "adopt" in reply:
        if reply["adopt"] in commands and commands[reply["adopt"]] is None:
            return f"none found, adopts {reply['adopt']}, blocked: its command failed and was not explained"
        return f"none found, adopts {reply['adopt']}"
    if "not_adopted" in reply:
        return f"none found, does not adopt another's: {reply['not_adopted']}"
    return "none found"


def settlement_reports(
    key: str, panel: list[Participant], initial: dict[str, dict[str, Any]], status: dict[str, dict[str, Any]]
) -> tuple[list[str], list[str]]:
    """Split the models' reports that a prediction is settled into standing and withdrawn ones.

    A report is withdrawn only when its cited claim was disproved and its author conceded.
    """
    standing, withdrawn = [], []
    for member in panel:
        flag = (initial[member.name].get("resolved") or {}).get(key)
        if not flag:
            continue
        cited = f"{Ask.label(member)}:{flag['claim']}"
        text = f"{flag['answer']} per {cited}"
        (withdrawn if status.get(cited, {}).get("status") == "withdrawn" else standing).append(text)
    return standing, withdrawn


def render_predictions(
    predictions: list[dict[str, Any]],
    panel: list[Participant],
    specs: list[str],
    initial: dict[str, dict[str, Any]],
    final: dict[str, dict[str, Any]],
    status: dict[str, dict[str, Any]] | None = None,
    commands: dict[str, str | None] | None = None,
) -> list[str]:
    """Tabulate each prediction: base rates, and probabilities before and after the disprove pass."""
    lines = [
        "## Predictions", "",
        ("With two models both numbers are shown; with more, the median and the range in brackets. Each model "
        "found its own base rate and gives it as a count of comparable cases. A prediction a model reports as "
        "already settled has no median, because what happened is not forecast; the report is the model's, and "
        "the cited claim is in the evidence check."), "",
        "| ID | Prediction | Resolves | Resolution source | Comparison class | Base rates | Before | After |",
        "|---|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    withdrawn_notes = []
    for item in predictions:
        key = item["id"]
        standing, withdrawn = settlement_reports(key, panel, initial, status or {})
        withdrawn_notes += [f"- **{key}:** {text}, which its model conceded." for text in withdrawn]
        if standing:
            base, before, after = "no median", "settled: " + "; ".join(standing), "no median"
        else:
            base = "; ".join(
                f"{Ask.label(m)}: {base_rate_text(m, key, initial, final, status or {}, commands)}" for m in panel
            )
            before = _figures(panel, [initial[m.name]["probabilities"][key] for m in panel])
            after = _figures(panel, [final[m.name]["probabilities"][key] for m in panel])
        question = item["question"] + (f" Baseline: {item['baseline']}" if item.get("baseline") else "")
        cells = (
            key, question, item["date"], item["resolution_source"], item["comparison_class"],
            base, before, after,
        )  # fmt: skip
        lines.append("| " + " | ".join(_cell(cell) for cell in cells) + " |")
    if withdrawn_notes:
        lines += [
            "", "A report that a prediction was settled was withdrawn, so its medians stand:", "", *withdrawn_notes,
        ]  # fmt: skip
    lines += [
        "", "Each model: base rate and its claim, then the probability before and after.", "",
        "| ID | " + " | ".join(_cell(spec) for spec in specs) + " |",
        "|---|" + "---|" * len(specs),
    ]  # fmt: skip
    for item in predictions:
        key = item["id"]
        cells = []
        for m in panel:
            base = base_rate_text(m, key, initial, final, status or {}, commands)
            cells.append(
                f"base {base}, "
                f"{initial[m.name]['probabilities'][key]:.2f} to {final[m.name]['probabilities'][key]:.2f}"
            )
        lines.append(f"| {key} | " + " | ".join(cells) + " |")
    explained = [f"- **{cited}:** {_cell(text)}" for cited, text in sorted((commands or {}).items()) if text]
    if explained:
        lines += ["", "A base-rate claim whose command failed, and its author's explanation:", "", *explained]
    return [*lines, ""]


def start_ask(args: argparse.Namespace) -> Ask:
    """Create the question's directory, or resume it with the same settings."""
    question = " ".join(args.question.split())
    directory = ADVICE_DIR / question_slug(question)
    excluded = exclusions(getattr(args, "exclude_url", None) or [])
    settings = {"question": question, "output": args.output, "panel": args.panel, "exclude_urls": excluded}
    path = directory / "ask.json"
    if path.is_file():
        saved = read_json(path)
        if saved.get("question") != question:
            raise AdviseError(
                f"{directory} holds another question, {saved.get('question')!r}: reword this one"
            )
        if [saved.get("output"), saved.get("panel"), saved.get("exclude_urls") or []] != [
            args.output, args.panel, excluded
        ]:
            raise AdviseError(
                f"{directory} was started with --output {saved.get('output')} and "
                f"{' '.join('--with ' + spec for spec in saved.get('panel') or [])}"
                f"{''.join(' --exclude-url ' + url for url in saved.get('exclude_urls') or [])}: "
                "repeat those, or delete the directory to start again"
            )
    elif directory.exists() and any(directory.iterdir()):
        raise AdviseError(f"{directory} already holds a topic for 'run'")
    else:
        directory.mkdir(parents=True, exist_ok=True)
        write_json(path, settings | {"created": dt.date.today().isoformat()})
    print(f"ask: {directory}")
    return Ask(directory, settings, args)


def load_ask(topic: str, args: argparse.Namespace) -> Ask:
    """Open an existing question by its directory name."""
    directory = ADVICE_DIR / topic
    return Ask(directory, read_json(directory / "ask.json"), args)


def decide(args: argparse.Namespace) -> None:
    """Record what the reader did with the advice."""
    if args.disposition == "applied" and not args.url:
        raise AdviseError(
            "an applied decision needs --url, the commit or pull request that applied it"
        )
    if args.url and not re.fullmatch(r"https://\S+", args.url):
        raise AdviseError("--url must be an https URL")
    topic_dir = ADVICE_DIR / args.topic
    if not (topic_dir / "ADVICE.md").is_file():
        raise AdviseError("there is no ADVICE.md to decide on")
    responses = load_responses(topic_dir, load_reviews(topic_dir))
    row = {
        "date": dt.date.today().isoformat(),
        "topic": args.topic,
        "disposition": args.disposition,
        "url": args.url,
    }
    row |= {
        "findings": len(responses),
        "accepted": sum(r["action"] == "accept" for r in responses.values()),
    }
    append_row(DECISIONS, DECISION_FIELDS, row | {"recheck": args.recheck.isoformat()})
    if not args.no_commit:
        commit(ROOT, DECISIONS, commit_title("decision", args.topic))


def report(today: dt.date) -> str:
    """Summarise the decisions and list the ones due for a recheck."""
    if not DECISIONS.is_file():
        return "No decisions recorded."
    with DECISIONS.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    applied = sum(row["disposition"] == "applied" for row in rows)
    findings, accepted = (
        sum(int(row[key]) for row in rows) for key in ("findings", "accepted")
    )
    lines = [
        f"{len(rows)} decisions, {applied} applied. {accepted} of {findings} review findings accepted."
    ]
    latest = {row["topic"]: row for row in rows}
    due = [
        row for row in latest.values() if dt.date.fromisoformat(row["recheck"]) <= today
    ]
    lines += [
        f"Recheck due {row['recheck']}: ./advise.py check {row['topic']}" for row in due
    ]
    return "\n".join(lines)


# Command line


def topic_name(value: str) -> str:
    """Accept a name that is safe as one path component."""
    if not TOPIC_PATTERN.fullmatch(value):
        raise argparse.ArgumentTypeError(
            "use letters, digits, '-' and '_', starting with a letter or digit"
        )
    return value


def model_name(value: str) -> str:
    """Accept a model identifier, and refuse one that lets a router choose."""
    if not MODEL_PATTERN.fullmatch(value) or value == "auto":
        raise argparse.ArgumentTypeError(
            "name one model: 'auto' can change it between calls"
        )
    return value


def participant_spec(value: str) -> str:
    """Accept interface:model."""
    interface, _, model = value.partition(":")
    if interface not in ("claude", "copilot"):
        raise argparse.ArgumentTypeError("use claude:MODEL or copilot:MODEL")
    return f"{interface}:{model_name(model)}"


def question_text(value: str) -> str:
    """Accept a question of reasonable length."""
    text = " ".join(value.split())
    if not text or len(text) > MAX_QUESTION_CHARS:
        raise argparse.ArgumentTypeError(f"give a question of 1 to {MAX_QUESTION_CHARS} characters")
    return text


def directory(value: str) -> Path:
    """Accept an existing directory."""
    path = Path(value).resolve()
    if not path.is_dir():
        raise argparse.ArgumentTypeError(f"{value} is not a directory")
    return path


def positive(kind: type) -> Any:
    """Build an argument type that accepts a number above zero."""

    def convert(value: str) -> Any:
        number = kind(value)
        if not 0 < number < float("inf"):
            raise argparse.ArgumentTypeError("must be above zero")
        return number

    return convert


def build_parser() -> argparse.ArgumentParser:
    """Define the command line."""
    parser = argparse.ArgumentParser(
        description="Put a question to several models, or produce advice whose evidence has been checked."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    topic = argparse.ArgumentParser(add_help=False)
    topic.add_argument("topic", type=topic_name)
    writes = argparse.ArgumentParser(add_help=False)
    writes.add_argument(
        "--no-commit", action="store_true", help="do not commit after each phase"
    )
    reads = argparse.ArgumentParser(add_help=False)
    reads.add_argument(
        "--context",
        type=directory,
        help="directory the question or advice is about; models may read it, not write it",
    )

    limits = argparse.ArgumentParser(add_help=False)
    limits.add_argument(
        "--max-lookups",
        type=positive(int),
        default=20,
        help="web lookups each researching session is told to stay under",
    )
    limits.add_argument(
        "--max-usd",
        type=positive(float),
        default=5.0,
        help="enforced limit for each Claude Code session",
    )

    ask = commands.add_parser(
        "ask",
        parents=[writes, reads, limits],
        help="put an open question to 2 to 4 models: frame, research alone, one disprove pass",
    )
    ask.add_argument("question", type=question_text)
    ask.add_argument(
        "--with", dest="panel", action="append", type=participant_spec, required=True,
        metavar="INTERFACE:MODEL", help="a panel member; give 2 to 4, ideally 3 from different families",
    )  # fmt: skip
    ask.add_argument("--output", choices=OUTPUTS, default="both")
    ask.add_argument(
        "--exclude-url", action="append", metavar="URL",
        help="an address on one host, and everything under it, that the panel must not use; repeat for more",
    )  # fmt: skip
    commands.add_parser(
        "new", parents=[topic], help="create a topic and its criteria file"
    )
    run = commands.add_parser(
        "run",
        parents=[topic, writes, reads, limits],
        help="advice on a concrete decision: draft, two blind reviews, one revision",
    )
    run.add_argument(
        "--author-model",
        type=model_name,
        default=os.environ.get("CLAUDE_MODEL", "opus"),
    )
    run.add_argument(
        "--second-reviewer", type=participant_spec, default=os.environ.get("ADVICE_SECOND_REVIEWER"),
        metavar="INTERFACE:MODEL", help="a strong model from another family, for example copilot:MODEL",
    )  # fmt: skip
    commands.add_parser(
        "check",
        parents=[topic, writes, reads],
        help="check the evidence of a topic or question again, without a model",
    )
    commands.add_parser(
        "summarize",
        parents=[topic, writes, reads, limits],
        help="write the summary and result of a question again from its recorded replies",
    )
    decision = commands.add_parser(
        "decide", parents=[topic, writes], help="record what was done with the advice"
    )
    decision.add_argument("disposition", choices=("applied", "rejected", "deferred"))
    decision.add_argument(
        "--url", help="commit, pull request, or issue that carries the decision"
    )
    decision.add_argument(
        "--recheck", type=dt.date.fromisoformat, required=True, metavar="YYYY-MM-DD"
    )
    commands.add_parser(
        "report", help="summarise decisions and list rechecks that are due"
    )
    return parser


def fail(message: object) -> NoReturn:
    """Print a diagnostic and exit."""
    print(f"advise.py: {message}", file=sys.stderr)
    raise SystemExit(1)


def check_panel(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Refuse a panel that cannot disagree, and warn about a weak one."""
    low, high = PANEL_SIZE
    if not low <= len(args.panel) <= high:
        parser.error(f"ask needs {low} to {high} --with")
    if len({spec.lower() for spec in args.panel}) != len(args.panel):
        parser.error("each --with must name a different model")
    if args.context:
        advice = ADVICE_DIR.resolve()
        question = advice / question_slug(args.question)
        if advice.is_relative_to(args.context) or args.context.is_relative_to(question):
            parser.error("--context must not overlap the advice directory: models would read each other's work")
    for warning in panel_warnings(args.panel):
        print(f"warning: {warning}", file=sys.stderr)


def main() -> None:
    """Run one command."""
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "ask":
            check_panel(parser, args)
            start_ask(args).all()
        elif args.command == "new":
            new_topic(args.topic)
        elif args.command == "run":
            if not args.second_reviewer:
                parser.error("run needs --second-reviewer or ADVICE_SECOND_REVIEWER")
            if args.second_reviewer == f"claude:{args.author_model}":
                parser.error("the second reviewer must not be the author's model")
            Run(args).all()
        elif args.command == "check":
            if (ADVICE_DIR / args.topic / "ask.json").is_file():
                load_ask(args.topic, args).check_again()
            else:
                Run(args).check_again()
        elif args.command == "summarize":
            if not (ADVICE_DIR / args.topic / "ask.json").is_file():
                raise AdviseError(f"{args.topic} is not a question from 'ask': there is no ask.json")
            load_ask(args.topic, args).resummarize()
        elif args.command == "decide":
            decide(args)
        else:
            print(report(dt.date.today()))
    except (AdviseError, cc.ClaimError, subprocess.CalledProcessError) as error:
        fail(error)


if __name__ == "__main__":
    main()
