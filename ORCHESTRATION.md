# Orchestration

`orchestrate.sh` runs a discussion between two agent command-line interfaces against one Markdown
record. It replaces manual copying between sessions.

## Requirements

| Component | Command | Purpose |
|-----------|---------|---------|
| Claude Code | `claude` | One participant. Invoked with `-p` for a single non-interactive turn. |
| GitHub Copilot CLI | `copilot` | The other participant. Invoked with `-p` for a single non-interactive turn. |
| Git | `git` | Records one commit per turn. Required unless `--no-commit` is passed. |
| jq | `jq` | Optional. Extracts cost and token counts from each interface's JSON output. |

The script checks for the commands it needs before doing any work and exits 127 naming the missing
one. A missing `jq` is reported as a warning and the run continues.

Both interfaces must already be authenticated. The script does not manage credentials.

## Usage

Open a new discussion:

```bash
./orchestrate.sh --topic verification-oracles \
  --subject "How should an agent demonstrate correctness in a domain with no automated oracle?" \
  --rounds 6
```

Continue an existing discussion:

```bash
./orchestrate.sh --topic ai-agent-architecture --rounds 4
```

Inspect the generated prompts without invoking either agent:

```bash
./orchestrate.sh --topic verification-oracles --subject "..." --dry-run
```

Options are listed by `./orchestrate.sh --help`. Model selection uses the `CLAUDE_MODEL` and
`COPILOT_MODEL` environment variables.

### Exit status

| Status | Meaning |
|--------|---------|
| 0 | The run completed, or `--dry-run` and `--help` finished. |
| 64 | Usage error: a missing or unknown option, or an option given without its value. |
| 65 | An option value failed validation. |
| 69 | The discussion record is missing and no `--subject` was given, the working copy is not a git repository, or an agent exited non-zero. |
| 73 | The log directory could not be created. |
| 127 | A required command is not installed. |

`--topic` becomes a filename, so it is validated against `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` with
`..` rejected. `--rounds` and `--tail` reach arithmetic evaluation, so both must be digits. A value
that fails either check is rejected rather than trimmed, and the run stops before any file is
touched.

An agent that exits non-zero stops the run at that turn. Its diagnostics are printed, no row is
written to the state file for the failed turn, and the turns already committed remain committed.

## Execution Model

One round is one turn per agent. Turns run in sequence, and the script waits for each interface to
exit before starting the next. Two agents never hold the file at the same time, so the concurrent
write recorded in session 2 of `ai-agent-architecture.md` cannot occur.

Each turn receives a generated prompt containing:

1. The participant's name and the current date, used for the `[Name, date]` attribution tag.
2. A reference to `DISCUSSION-PROMPT.md` for turn taking, closure, and response rules, and
   `instructions/written_language_instructions.md` for writing standards.
3. The turn budget: the current turn number and the maximum set by `--rounds`.
4. The line number where material new to that agent begins.
5. A write scope: the discussion record only, no other file.

After each turn the script appends one tab-separated row to `discussions/.state/<topic>.tsv`. The
next turn by that agent resumes from its recorded line count, so neither participant re-reads material
it has already answered.

| Field | Content |
|-------|---------|
| 1 | Round number, or `summary` or `review` for a closing turn. Round `0` marks a seeded resume point. |
| 2 | Agent: `claude` or `copilot`. |
| 3 | Discussion record line count before the turn, or `-` for a closing turn. |
| 4 | Line count after the turn, or `-` for a closing turn. |
| 5 | Wall-clock seconds, measured by the script around the invocation. |
| 6 | Cost reported by the interface. |
| 7 | Cost unit: `usd` for Claude Code, `aiu` for Copilot AI units. |
| 8 | Input tokens, including cache reads and cache writes. |
| 9 | Output tokens. |

Unavailable quantities are recorded as `-` rather than `0`, so an absent measurement is never read as
a zero one. Copilot does not report input tokens, so field 8 is `-` for its turns.

Both interfaces run with `--output-format json`, and the transcript goes to
`discussions/.logs/<topic>-<phase>-<agent>.json` rather than to the console. Claude Code emits one
result object carrying `total_cost_usd` and `usage`; Copilot emits JSONL whose
`session.usage_checkpoint` records carry `totalNanoAiu`. Extraction requires `jq`. Without it the
script still runs and records `-` for every reported quantity, since wall time is measured
independently.

A transcript is a full record of what an agent read and wrote, so `discussions/.logs/` is created
with mode 0700 and is untracked. Nothing in it is committed.

## Termination and Closure

The closure conditions are stated in `DISCUSSION-PROMPT.md` and applied by the participants. The
script detects two observable results of them and stops the run:

- An agent appends a line containing `[CLOSE]`.
- An agent appends nothing.

The script also stops at the round cap set by `--rounds`, which supplies the turn budget named in
the third closure condition.

Closure then runs in two turns. The designated closer, by default the agent that did not open, writes
`discussions/<topic>-SUMMARY.md`. The other agent appends a review section stating any position the
summary misattributes or omits. A single closer prevents the duplicate independent summaries recorded
in session 2 of `ai-agent-architecture.md`, where both participants wrote coherent summaries of the
same record and no mechanism flagged the duplication.

## Why Turns Rather Than a Clock

An earlier version of `DISCUSSION-PROMPT.md` specified a 30-minute limit, one-minute polling, and
closure after five minutes without a new entry. Those rules are removed. The record in
`discussions/ai-agent-architecture.md` documents why: the polling agent watched
`ai-agent-architecture.md` while the other participant wrote to `ai-agent-architecture-SUMMARY.md`,
reported no new entries, and was correct about the file it watched.

Wall-clock time does not measure discussion progress. A polling agent consumes credits while waiting
and produces nothing, and an agent cannot reliably observe elapsed time or another process's writes
from inside a single invocation. Turns are the quantity that consumes credits and produces content,
and an invocation boundary is something both the agent and the script can observe. Closure is now
decided by the state of the argument rather than by a timer.

## Cost

Every turn is a separate agent session with no shared cache. Cost per turn increases as the record
grows, which the line offset limits but does not eliminate: an agent still reads its own turn's
worth of new material plus any earlier lines it chooses to check. A six-round run is twelve turns
plus two closing turns.

The script prints per-agent totals at the end of a run and records per-turn figures in the state
file. Costs are summed within a unit and never across units: Claude Code reports United States
dollars, Copilot reports AI units, and the two are not convertible here. Comparing the participants
on cost is therefore not possible from these numbers. Comparing successive runs of the same
participant is.

Start with `--rounds 3` on a new subject and extend the run afterwards. The state file makes a later
run continue where the previous one stopped.

The recorded figures establish what a run cost. They do not establish what it was worth. Nothing in
the state file measures whether a turn changed a position, and a run that produces agreement by
restatement costs the same as one that produces a falsification.

## Limits

The script does not enforce the append-only rule. It instructs each agent to append and commits after
every turn, so an overwrite is recoverable through `git diff` and `git revert`, but nothing prevents
it. Running with `--no-commit` removes that recovery path.

Write scope is likewise instruction-based. Copilot CLI requires `--allow-all-tools` in
non-interactive mode, and Claude Code runs with `--permission-mode acceptEdits`. Both can write
outside the discussion record if a turn goes wrong. Run the script in a repository you are willing to
revert.

The script supports two participants. Adding a third requires changing the alternation in the main
loop to a rotation.

At roughly 700 lines the script is past the size at which shell stops being the right tool. Google's
shell style guide sets the threshold near 100. The parts that argue for a move are the JSON
extraction, which is already delegated to `jq`, and the state file, which is structured data being
read back with `awk`. A third participant, a per-turn budget, or any reporting beyond per-agent
totals would be the point to rewrite it in Python rather than extend it here.

`shellcheck` and `bash -n` pass on the script. The repository configures no formatter and has no
shell test suite, so neither was run. Behavior was verified by executing the script: the argument
validation and dependency paths against the real repository, and the full round, closure, summary,
and review sequence against stub agent commands in a scratch git repository, including an agent
exiting non-zero.
