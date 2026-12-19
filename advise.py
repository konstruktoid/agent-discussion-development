#!/usr/bin/env python3
"""Produce advice whose evidence has been checked before anyone acts on it.

One session drafts. A script checks the evidence. Two reviewers work blind, in
separate directories, with no shell, no web access, and no sight of each other.
The author answers each finding, and a reviewer may reply once to a refusal.
See README.md for the method and ORCHESTRATION.md for operation and limits.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

import check_claims as cc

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
CLAUDE_AUTHOR = (*CLAUDE_READ, "WebSearch", "WebFetch", "Write", "Edit")
COPILOT_READ = "view,grep,glob"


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
    decoder = json.JSONDecoder()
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


def reviewer_command(reviewer: Participant, prompt: str) -> list[str]:
    """Build a reviewer's command: read-only, no shell, no web, no servers."""
    if reviewer.interface == "claude":
        return [
            "claude", "-p", "--model", reviewer.model, "--restricted", "--strict-mcp-config",
            "--permission-mode", "dontAsk", "--tools", ",".join(CLAUDE_READ),
            "--no-session-persistence", "--output-format", "json",
        ]  # fmt: skip
    return [
        "copilot", "-p", prompt, "--model", reviewer.model,
        f"--available-tools={COPILOT_READ}", f"--allow-tool={COPILOT_READ}",
        "--disable-builtin-mcps", "--no-custom-instructions", "--no-ask-user",
        "--no-color", "--output-format=json",
    ]  # fmt: skip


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


def validate_draft(topic_dir: Path) -> None:
    """Check that the draft and the claims file agree with each other."""
    claims = {claim["id"]: claim for claim in cc.load_claims(topic_dir / "claims.json")}
    draft = topic_dir / "draft.md"
    if not draft.is_file():
        raise AdviseError("draft.md does not exist")
    text = draft.read_text(encoding="utf-8")
    # Accept [C1] and [C1, C2].
    cited = {
        name
        for group in re.findall(r"\[(C\d+(?:\s*,\s*C\d+)*)\]", text)
        for name in re.findall(r"C\d+", group)
    }
    if unknown := sorted(cited - claims.keys()):
        raise AdviseError(
            f"draft.md cites claims that do not exist: {', '.join(unknown)}"
        )
    if unused := sorted(
        name
        for name, claim in claims.items()
        if claim["load_bearing"] and name not in cited
    ):
        raise AdviseError(
            f"draft.md does not cite load-bearing claims: {', '.join(unused)}"
        )
    if (words := len(text.split())) > MAX_WORDS:
        print(
            f"  warning: the draft is {words} words, and the limit is {MAX_WORDS}",
            file=sys.stderr,
        )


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
    """Write a JSON file."""
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def commit(root: Path, path: Path, message: str) -> None:
    """Commit one path and leave anything else the operator has staged alone."""
    git = ["git", "-C", str(root)]
    subprocess.run([*git, "add", "--", str(path)], check=True)
    if subprocess.run(
        [*git, "diff", "--cached", "--quiet", "--", str(path)], check=False
    ).returncode:
        subprocess.run(
            [*git, "commit", "-q", "-m", message, "--", str(path)], check=True
        )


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


def render(topic_dir: Path) -> str:
    """Build the advisory. No model writes the evidence table or the dissent."""
    claims = cc.load_claims(topic_dir / "claims.json")
    checks = read_json(topic_dir / "checks.json")
    findings = load_reviews(topic_dir)
    responses = load_responses(topic_dir, findings)

    lines = [
        (topic_dir / "draft.md").read_text(encoding="utf-8").rstrip(),
        "",
        "## Evidence Check",
        "",
    ]
    lines += [
        "`quote-found` means the words are in the source. It does not mean they support the claim.",
        "",
    ]
    lines += [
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


class Run:
    """The phases of one topic."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.topic = args.topic
        self.dir = ADVICE_DIR / args.topic
        self.context = getattr(args, "context", None)
        self.args = args

    def _has(self, *names: str) -> bool:
        return all((self.dir / name).is_file() for name in names)

    def _commit(self, label: str) -> None:
        if not self.args.no_commit:
            commit(ROOT, self.dir, f"Record {label} for {self.topic}")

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
        self._commit("draft")

    def check(self) -> None:
        """Check the evidence without a model."""
        print("check: fetching sources and looking for each quote")
        validate_draft(self.dir)
        report = cc.check_claims(self.dir, self.context, confirm_command)
        for line in cc.problems(cc.load_claims(self.dir / "claims.json"), report):
            print(f"  {line}")
        self._commit("evidence check")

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
                reviewer_command(reviewer, prompt),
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
        self._commit("reviews")

    def revise(self) -> None:
        """Have the author answer each finding and correct the draft."""
        findings = load_reviews(self.dir)
        checked = cc.problems(
            cc.load_claims(self.dir / "claims.json"),
            read_json(self.dir / "checks.json"),
        )
        if not findings and not checked:
            print("revise: nothing to answer")
            write_json(self.dir / "response.json", {"responses": []})
        else:
            task = (
                f"Today is {dt.date.today()}. Task: the Revision section. Answer these findings: {', '.join(findings) or 'none'}.\n"
                f"Use at most {self.args.max_lookups} web searches and page fetches in total."
            )
            self._author("revise", ("draft.md", "claims.json", "response.json"), task)
        load_responses(self.dir, findings)
        validate_draft(self.dir)
        self._commit("revision")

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
        self._commit("advisory")
        print(
            f"\nAdvice: {self.dir / 'ADVICE.md'}\n{cost_summary(self.dir / 'state.tsv')}"
        )

    def all(self) -> None:
        """Run every phase that has not completed."""
        if not self._has("draft.md", "claims.json"):
            self.draft()
        if not self._has("response.json"):
            self.check()
            self.review()
            self.revise()
        self.check()
        self.rebut()
        self.finish()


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
    text = f"Cost: {usd:.2f} USD and {credits:.2f} AI credits, about {usd + credits * USD_PER_AI_CREDIT:.2f} USD in total"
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
        commit(ROOT, DECISIONS, f"Record decision for {args.topic}")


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


def reviewer_spec(value: str) -> str:
    """Accept interface:model."""
    interface, _, model = value.partition(":")
    if interface not in ("claude", "copilot"):
        raise argparse.ArgumentTypeError("use claude:MODEL or copilot:MODEL")
    return f"{interface}:{model_name(model)}"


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
        description="Produce advice whose evidence has been checked."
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
        help="directory the advice is about; readable by the author",
    )

    commands.add_parser(
        "new", parents=[topic], help="create a topic and its criteria file"
    )
    run = commands.add_parser(
        "run",
        parents=[topic, writes, reads],
        help="run every phase that has not completed",
    )
    run.add_argument(
        "--author-model",
        type=model_name,
        default=os.environ.get("CLAUDE_MODEL", "opus"),
    )
    run.add_argument(
        "--second-reviewer", type=reviewer_spec, default=os.environ.get("ADVICE_SECOND_REVIEWER"),
        metavar="INTERFACE:MODEL", help="a strong model from another family, for example copilot:MODEL",
    )  # fmt: skip
    run.add_argument(
        "--max-lookups",
        type=positive(int),
        default=20,
        help="web lookups the author is told to stay under",
    )
    run.add_argument(
        "--max-usd",
        type=positive(float),
        default=5.0,
        help="enforced limit for each author session",
    )
    commands.add_parser(
        "check",
        parents=[topic, writes, reads],
        help="check the evidence again, without a model",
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


def main() -> None:
    """Run one command."""
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "new":
            new_topic(args.topic)
        elif args.command == "run":
            if not args.second_reviewer:
                parser.error("run needs --second-reviewer or ADVICE_SECOND_REVIEWER")
            if args.second_reviewer == f"claude:{args.author_model}":
                parser.error("the second reviewer must not be the author's model")
            Run(args).all()
        elif args.command == "check":
            Run(args).check()
        elif args.command == "decide":
            decide(args)
        else:
            print(report(dt.date.today()))
    except (AdviseError, cc.ClaimError, subprocess.CalledProcessError) as error:
        fail(error)


if __name__ == "__main__":
    main()
