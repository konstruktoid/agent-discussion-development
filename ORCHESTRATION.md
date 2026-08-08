# Orchestration

`orchestrate.sh` runs a discussion between two participants against one Markdown record, then has
the analyst write an advisory and the challenger file its dissent against it. It replaces manual
copying between sessions.

The advisory is the output. The record is how it was arrived at.

## Requirements

| Component | Command | Purpose |
|-----------|---------|---------|
| Claude Code | `claude` | Interface for a slot declared `--agent claude`. Invoked with `-p` for a single non-interactive turn. |
| GitHub Copilot CLI | `copilot` | Interface for a slot declared `--agent copilot`. Invoked with `-p` for a single non-interactive turn. |
| Git | `git` | Records one commit per turn. Required unless `--no-commit` is passed. |
| jq | `jq` | Optional. Extracts cost and token counts from each interface's JSON output. |

The script checks for the commands it needs before doing any work and exits 127 naming the missing
one. Only the interfaces the configured slots actually use are required: a run with both slots on
`claude` does not need `copilot` installed. A missing `jq` is reported as a warning and the run
continues.

Each interface in use must already be authenticated. The script does not manage credentials.

Both interfaces are invoked with network access, because the participants are required to research
the topic rather than argue from the record alone. Copilot runs with `--allow-all-urls`, and Claude
Code has its own web tools. A run in an environment without network access still completes, but every
claim about the world in it will be tagged `[Unsourced]`.

## Participants, Roles, and Slots

A participant is a **slot**, and a slot carries four independent values:

| Value | Set by | Used for |
|-------|--------|----------|
| Slot id | `--slot` | Column 2 of the state file, the log filename, `--first`. |
| Role | `--role` | Which rules file the turn cites, and who writes the advisory. |
| Display name | `--name` | The `[Name, date]` tag, the prompts, the commit message subject. |
| Interface | `--agent` | Which binary runs, and which JSON shape `extract_usage` parses. |
| Model | `--model` | The `--model` argument passed to that binary. |

### The Roles

The two roles are not symmetric, and the asymmetry is the point.

| Role | Rules | Does |
|------|-------|------|
| `analyst` | `roles/analyst.md` | Keeps a recommendation on the record from its first turn. Writes `<topic>-ADVICE.md`. |
| `challenger` | `roles/challenger.md` | Attacks the recommendation, its evidence, and its unstated assumptions. Appends the dissent to the advisory. |

Exactly one slot of each role is required. The script rejects two analysts and two challengers with
status 65: two analysts produce two recommendations that nobody tested, and two challengers produce
objections to nothing. Neither ends with an advisory.

Roles decide the run's structure, so several options follow from them rather than being set
separately:

- The analyst opens, because the challenger has nothing to attack until a recommendation exists.
  `--first` overrides this, and the opening prompt adapts: a challenger that opens states the bar a
  recommendation will have to clear rather than proposing one.
- The analyst writes the advisory and the challenger writes the dissent. There is no `--closer`
  option: the role already determines it, and letting the challenger write the advisory would
  contradict the rules it operates under.

Role defaults follow declaration order, not the slot id: the first slot declared is the analyst, the
second is the challenger. A role is a job in the discussion and has nothing to do with which binary
runs.

### Separating Identity From Interface

Separating the four values is what allows one interface to occupy both slots. When the id, the
binary, and the model are one identifier, the only discussion the script can express is one between
two different interfaces.

`--role`, `--agent`, `--model`, and `--name` modify the most recently declared `--slot`. Declaring
one before any `--slot` is a usage error rather than a default.

Two slots may share an interface and a model. They may not share an id, a display name, or a role:
the record identifies a turn by the display name, the state file by the id, and the closing phase by
the role, so a collision makes the participants indistinguishable to one of the three. The script
rejects each collision before running anything.

Omitting `--slot` entirely selects the default pair:

```bash
--slot claude  --agent claude  --model "${CLAUDE_MODEL}"  --name "Claude Code" --role analyst
--slot copilot --agent copilot --model "${COPILOT_MODEL}" --name Copilot      --role challenger
```

Because the default ids are `claude` and `copilot`, existing state files resume unchanged.

## Usage

Ask a topic:

```bash
./orchestrate.sh --topic verification-oracles \
  --subject "How should an agent demonstrate correctness in a domain with no automated oracle?" \
  --rounds 3
```

The subject is the question you want answered, not a title. "What should we do about X, given Y" is
a subject. "X" is not: the analyst has to guess what you wanted to know, and the guess goes into the
advisory as an unstated assumption.

Continue an existing discussion:

```bash
./orchestrate.sh --topic verification-oracles --rounds 3
```

Run one model against itself, with the format held constant:

```bash
./orchestrate.sh --topic self-play --subject "..." --rounds 3 \
  --slot claude-a --agent claude --model opus --name "Claude A" --role analyst \
  --slot claude-b --agent claude --model opus --name "Claude B" --role challenger
```

Run two interfaces with both models pinned:

```bash
./orchestrate.sh --topic cross-family --subject "..." --rounds 3 \
  --slot claude  --agent claude  --model opus          --name "Claude Code" --role analyst \
  --slot copilot --agent copilot --model gpt-5.3-codex --name Copilot       --role challenger
```

Discuss the repository itself, keeping it out of the advisory corpus:

```bash
./orchestrate.sh --topic harness-cost --dir meta --subject "..." --rounds 3
```

Inspect the generated prompts without invoking either agent:

```bash
./orchestrate.sh --topic verification-oracles --subject "..." --dry-run
```

Options are listed by `./orchestrate.sh --help`. `CLAUDE_MODEL` and `COPILOT_MODEL` supply the
default model for a slot that does not state one; `--model` overrides them per slot.

Pin `COPILOT_MODEL`. Its default is `auto`, and a router then selects a model per invocation, so a
participant named once in the record may be several models across a run. `meta/repository-future.md`
records a discussion in which this happened and went unnoticed for two rounds.

### Exit status

| Status | Meaning |
|--------|---------|
| 0 | The run completed, or `--dry-run` and `--help` finished. |
| 64 | Usage error: a missing or unknown option, or an option given without its value. |
| 65 | An option value failed validation. |
| 69 | The discussion record is missing and no `--subject` was given, the working copy is not a git repository, or an agent exited non-zero. |
| 73 | The log directory could not be created. |
| 127 | A required command is not installed. |

`--topic` and `--dir` both become path components, so each is validated against
`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` with `..` rejected. `--rounds` and `--tail` reach arithmetic
evaluation, so both must be digits. A value that fails either check is rejected rather than trimmed,
and the run stops before any file is touched.

Slot values are validated on the same principle, each against what it reaches:

| Value | Pattern | Reaches |
|-------|---------|---------|
| Slot id | `^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$`, `..` rejected | A log filename, a state file column, an associative array key. |
| Role | `analyst` or `challenger` | Which rules file the prompt cites, and the closing phase. |
| Model | `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}$` | An agent's argument vector. |
| Display name | `^[^[:cntrl:]]{1,64}$` | A prompt and a commit message subject. |

A slot id is validated when `--slot` is parsed rather than later, because it becomes an array key the
moment it is accepted. Declaring more than two slots, declaring one twice, giving fewer than two,
giving a slot whose id is not an interface name without an explicit `--agent`, and giving two slots
the same role, are each rejected with status 65.

An agent that exits non-zero stops the run at that turn. Its diagnostics are printed, the turns
already committed remain committed, and a row is written to the state file recording what the failed
turn cost. A turn can spend money and produce no text: a session limit ended round 2 of
`meta/repository-direction-rerun` after 0.5052575 United States dollars and 4,191 output tokens
(`api_error_status` 429 in `meta/.logs/repository-direction-rerun-r2-claude.json`, 2026-08-08).
Discarding that row would leave the state file understating the run.

## Execution Model

One round is one turn per agent. Turns run in sequence, and the script waits for each interface to
exit before starting the next. Two agents never hold the file at the same time.

Each turn receives a generated prompt containing:

1. The participant's name, its role, and the current date.
2. A reference to its role rules, to `DISCUSSION-PROMPT.md` for turn taking, evidence, closure, and
   response rules, and to `instructions/written_language_instructions.md` for writing standards.
3. The research clause: investigate outside the record, cite what you find, date anything about the
   future.
4. The turn budget: the current turn number and the maximum set by `--rounds`.
5. The line number where material new to that agent begins.
6. A write scope: the discussion record only, not the advisory.

The final turn of the budget receives different closing instructions from every earlier turn. Earlier
turns are told how to close on convergence. The final turn is told that the budget ends with it, and
that it must state the recommendation as it stands rather than produce a status report. An exhausted
budget is not a reason to withhold a recommendation, and the advisory is written from that turn.

After each turn the script appends one tab-separated row to `<dir>/.state/<topic>.tsv`. The next turn
by that agent resumes from its recorded line count, so neither participant re-reads material it has
already answered.

The advisory turn is the exception: it reads the record from line 1. Every other turn is answering
the turn before it, and a line offset is the right scope for that. The advisory is not answering
anything. Its corrections, its rejected options, and its account of where the challenger objected and
was answered are spread across the discussion, so an analyst resuming from its own last turn would
write them from the final exchange alone.

| Field | Content |
|-------|---------|
| 1 | Round number, or `advice` or `dissent` for a closing turn. Round `0` marks a seeded resume point. |
| 2 | Slot id, not the interface: two slots on one interface must stay distinguishable here, and this is the column `resume_line` matches on. |
| 3 | Discussion record line count before the turn, or `-` for a closing turn. |
| 4 | Line count after the turn, `-` for a closing turn, and `-` for a failed turn. |
| 5 | Wall-clock seconds, measured by the script around the invocation. |
| 6 | Cost reported by the interface. |
| 7 | Cost unit: `usd` for Claude Code, `aiu` for Copilot AI units. |
| 8 | Input tokens, including cache reads and cache writes. |
| 9 | Output tokens. |

Unavailable quantities are recorded as `-` rather than `0`, so an absent measurement is never read as
a zero one. Copilot does not report input tokens, so field 8 is `-` for its turns.

A numeric field 3 with `-` in field 4 identifies a failed turn, since a closing turn carries `-` in
both. Its cost counts in the per-slot totals, because it was spent. `resume_line` ignores it, so the
slot re-reads from the line it started at when the run is resumed.

Both interfaces run with `--output-format json`, and the transcript goes to
`<dir>/.logs/<topic>-<phase>-<slot>.json` rather than to the console. The filename carries the slot
id, not the interface, so two slots sharing an interface do not overwrite each other's transcript.
Which parser runs is chosen by the slot's interface: Claude Code emits one result object carrying
`total_cost_usd` and `usage`; Copilot emits JSONL whose `session.usage_checkpoint` records carry
`totalNanoAiu`. Extraction requires `jq`. Without it the script still runs and records `-` for every
reported quantity, since wall time is measured independently.

A transcript is a full record of what an agent read and wrote, so the log directory is created with
mode 0700 and is untracked. Nothing in it is committed.

The state file is committed with the record and the advisory in each turn's commit, so a run leaves
nothing uncommitted behind it. Its rows are the only account of what a run cost, and they are worth
no more than the history that keeps them.

## Termination and Closure

The closure conditions are stated in `DISCUSSION-PROMPT.md` and applied by the participants. The
script detects two observable results of them and stops the run:

- An agent appends a line containing `[CLOSE]`.
- An agent appends nothing.

The script also stops at the round cap set by `--rounds`, which supplies the turn budget.

The intended ending is convergence: a recommendation is on the record, and the challenger has either
accepted it or has a dissent to file rather than an objection to raise. A run that ends at the round
cap has not converged, and the advisory it produces carries more open questions.

Closure then runs in two turns, in an order fixed by the roles rather than by who spoke last:

1. The analyst writes `<dir>/<topic>-ADVICE.md` to the structure in `templates/ADVICE.md`, leaving
   the `Dissent` heading empty.
2. The challenger appends `Dissent by <name>` beneath it.

A single writer prevents the duplicate independent summaries recorded in an earlier session, where
both participants wrote coherent summaries of the same record and no mechanism flagged the
duplication.

## Why Turns Rather Than a Clock

An earlier version of `DISCUSSION-PROMPT.md` specified a 30-minute limit, one-minute polling, and
closure after five minutes without a new entry. Those rules are removed. The polling agent watched
one file while the other participant wrote to a different one, reported no new entries, and was
correct about the file it watched.

Wall-clock time does not measure discussion progress. A polling agent consumes credits while waiting
and produces nothing, and an agent cannot reliably observe elapsed time or another process's writes
from inside a single invocation. Turns are the quantity that consumes credits and produces content,
and an invocation boundary is something both the agent and the script can observe.

## Cost

Every turn is a separate agent session with no shared cache. A three-round run is six turns plus two
closing turns.

The script prints per-slot totals at the end of a run and records per-turn figures in the state file.
Costs are summed within a unit and never across units: Claude Code reports United States dollars,
Copilot reports AI units, and the two are not convertible here. Comparing participants on cost across
interfaces is therefore not possible from these numbers. Comparing successive runs of the same
participant is, and so is comparing two slots that share an interface.

What the existing measurements in `meta/.state/` show:

- Cost tracks invocations multiplied by tool-use iterations per invocation, not the length of the
  record. In one turn, a 5,801-byte record accounted for under two percent of 85,244 input tokens.
- The closing turn was the most expensive in the corpus at 177,140 input tokens. It is the first
  place to look when a run costs more than it should.
- Requiring research raises per-turn cost, because each search or fetch is another tool-use iteration
  resubmitting the accumulated context. This is a deliberate trade: an unresearched advisory is
  cheaper and worth less.

`--rounds` defaults to 3, which is eight invocations with the closing phase, and is the shortest run
that yields a recommendation, an attack, and a revision. Extend a discussion that is still moving
rather than starting long. The state file makes a later run continue where the previous one stopped.

The recorded figures establish what a run cost. They do not establish what it was worth. Nothing in
the state file measures whether the advice was taken, and a run that produces agreement by
restatement costs the same as one that produces a correction.

## Limits

The script does not enforce the append-only rule. It instructs each agent to append and commits after
every turn, so an overwrite is recoverable through `git diff` and `git revert`, but nothing prevents
it. Running with `--no-commit` removes that recovery path.

Write scope is likewise instruction-based. Copilot CLI requires `--allow-all-tools` and
`--allow-all-urls` in non-interactive mode. Claude Code runs with `--permission-mode acceptEdits`
plus `--allowedTools WebSearch WebFetch Bash`. Both can therefore search the web, fetch pages, run
commands, and write outside the discussion record if a turn goes wrong. Run the script in a
repository you are willing to revert, and do not run it in one holding credentials you would not
show a web request.

The Claude Code grant is deliberate and was added after the first real run. `acceptEdits` approves
file edits and nothing else, so the analyst's `WebSearch`, `WebFetch`, and `Bash` calls were refused
on every turn of `meta/repository-direction.md` while the challenger ran unrestricted. Every external
claim in that advisory came from the challenger, and the analyst recorded accepting its figures on
report rather than on its own inspection. A format whose only citation check is one participant
following the other's sources does not work when one participant cannot retrieve. The permission
layer never sees the prompt, so requiring research in `DISCUSSION-PROMPT.md` grants nothing.

The two interfaces are still not equally trusted by their own harnesses, and neither grant is
narrowed to read-only operations. Tightening `Bash` to a command allowlist would fit the analyst's
actual use, which is reading state files, counting words, and running `git log`, but an allowlist
that blocks a legitimate check silently returns the format to the failure above.

The roles are instructions, not mechanisms. Nothing stops an analyst from producing a survey instead
of a recommendation, or a challenger from raising objections against claims nothing rests on. The
structure of the advisory makes both failures visible to a reader, which is the available remedy.

Nothing verifies a citation. A participant that cites a source the other does not check has made an
unchecked claim wearing the appearance of evidence. The challenger is instructed to follow the
citations the recommendation rests on, and that is the only check in the system.

The script supports exactly two slots. Adding a third requires changing the alternation in the main
loop to a rotation; the slot maps themselves already hold any number. A third role would also need
its own place in the closing phase, which currently has exactly two turns.

Two slots on one interface are separate participants to the script and to the record, but not to the
interface. Each turn is still a fresh session with no shared cache, so neither slot can see the
other's hidden reasoning, but nothing prevents an operator from reading the pair as more independent
than it is. The state file records the id, the display name is in the record, and neither says which
model produced a turn. The resolved model is not a recorded field.

At roughly 1,000 lines the script is past the size at which shell stops being the right tool. Google's
shell style guide sets the threshold near 100. The parts that argue for a move are the JSON
extraction, which is already delegated to `jq`, the state file, which is structured data being read
back with `awk`, and the slot configuration, which is a record type expressed as four parallel
associative arrays. A third participant, a per-turn budget, or any reporting beyond per-slot totals
would be the point to rewrite it in Python rather than extend it here.

## Verification

`shellcheck` and `bash -n` pass on the script. The repository configures no formatter and has no
shell test suite, so neither was run. Behaviour was verified by executing the script: argument
validation and dependency paths against the real repository, and the full round, closure, advisory,
and dissent sequence against stub agent commands in a scratch git repository.

The role and directory separation was verified the same way, by execution rather than by inspection:

- A full run with the default pair produces round rows, an `advice` row for the analyst and a
  `dissent` row for the challenger, per-slot log files, per-slot usage totals, and one commit per
  turn with the advisory committed under the label `advisory`.
- The analyst writes `<topic>-ADVICE.md` and the challenger appends to it, in that order, whichever
  slot was declared first.
- Rejection paths exit 64 or 65 with a named diagnostic: two analysts, two challengers, an unknown
  role, `--role` before any `--slot`, `--role` with no value, `--dir` containing a slash, `..`, or a
  traversal, and the removed `--closer` option.
- `--dir meta` places the record, the advisory, the state file, and the logs under `meta/`, leaving
  `discussions/` untouched.
- `[CLOSE]` in round 1 stops the run and proceeds to the advisory phase.
- `--dry-run` prints an opening prompt for the first turn and turn prompts thereafter, matching what
  a real run would send.

Verification used stub agents, so it establishes that the script routes, records, and terminates
correctly. It establishes nothing about the quality of the advice two real agents produce under these
roles. That is measured by reading an advisory and acting on it.
