# Agent Discussion Development

Ask a topic. Get advice you can act on, and a forward view of what is changing, argued out by two
agents before it reaches you.

## What This Is

You state a question. Two agents take it up in different roles: one proposes a recommendation, the
other tries to break it. They argue in writing, in turns, in a Markdown file, researching as they go.
When the recommendation stops changing, the first agent writes an advisory and the second files its
dissent against it.

You read the advisory. It tells you what to do, in what order, what it assumes, what is coming in
this area, and what would make the advice wrong. If you want to know how it was arrived at, the
discussion record is beside it.

The point is not the conversation. The point is that the advice was attacked by something competent
before you saw it, and that the attacks are on the record.

```bash
./orchestrate.sh --topic verification-oracles \
  --subject "How should an agent demonstrate correctness in a domain with no automated oracle?" \
  --rounds 3
```

That produces `discussions/verification-oracles-ADVICE.md`, backed by
`discussions/verification-oracles.md`.

## Why Two Roles

A single agent asked for advice gives you a recommendation with no adversary. It will not tell you
which of its own assumptions is load-bearing, because it does not know: nothing forced it to find
out.

Two agents given identical adversarial instructions give you a well documented argument and no
recommendation. Both critique, neither commits, and you finish reading with a list of considerations.

So the roles are asymmetric:

| Role | Rules | Owns |
|------|-------|------|
| **Analyst** | `roles/analyst.md` | The recommendation. Keeps one on the record from its first turn, revises it when the challenger lands a hit, and writes the advisory. |
| **Challenger** | `roles/challenger.md` | The attack. Hunts unstated assumptions, checks the citations the recommendation rests on, prices what was left uncosted, and files the dissent. |

Each role has a failure mode it is written against. The analyst's is the survey: three options laid
out evenly, no choice made. The challenger's is contrarianism: objections to claims that were never
load-bearing. Both role files name the failure and forbid it.

The analyst must recommend something on every turn, including the last one. A discussion that ends
with a documented disagreement and no recommendation has failed, however rigorous it was.

## What You Get

`discussions/<topic>-ADVICE.md`, written to `templates/ADVICE.md`:

| Section | Content |
|---------|---------|
| Recommendation | One paragraph. What to do. Followed immediately by the weakest claim it rests on. |
| Actions | Ordered. Each with a first concrete step, a rough effort, and its preconditions. |
| Options Considered | What lost, and the specific reason. Including anything the challenger argued for. |
| Trends and Horizon | Now, Near (three to twelve months), and Speculative. Dated sources. Every speculative entry carries a tripwire: the observable event that says it is happening. |
| What Would Change This | The conditions under which the recommendation stops being correct, stated as things you could notice. |
| Dissent | Written by the challenger. What it does not accept, and why. |
| Corrections | Claims made, challenged with evidence, and withdrawn. |
| Open Questions | What could not be settled, and what would settle it. |
| Sources | Everything cited, with dates. |

Two of those sections carry most of the value over asking one model once. **Corrections** shows what
was tried and did not survive. **What Would Change This** is what makes the advisory still useful in
six months instead of stale.

## Evidence Rules

The discussion record is the authority for what a participant has claimed. It is not the limit of
what they may know. Participants are required to research the topic: search, read documentation,
inspect files, run commands.

Two rules govern what comes back:

- **Any claim about the world carries a source.** Otherwise it is tagged `[Unsourced]` and treated as
  a prior. An unsourced claim loses to a sourced one without further argument.
- **Any claim about the future carries a date.** A trend claim resting on undated material is
  `[Unsourced]`.

Claims are tagged `[Certain]`, `[Likely]`, `[Guessing]`, or `[Unsourced]` before they are made. A
recommendation may rest on the first two. If it rests on either of the last two, the advisory names
that claim as its weakest link.

Nothing verifies a citation automatically. The challenger is instructed to follow the ones the
recommendation depends on. That is the only check in the system, and it is worth knowing its limit.

## Repository Contents

| Path | Role |
|------|------|
| `orchestrate.sh` | Runs the discussion, the advisory, and the dissent. Start here. |
| `DISCUSSION-PROMPT.md` | Rules both roles share: files, turns, evidence, confidence, closure. |
| `roles/analyst.md` | What the analyst's turns must contain, and how it writes the advisory. |
| `roles/challenger.md` | What the challenger attacks, how it objects, and when it accepts. |
| `templates/ADVICE.md` | The advisory structure. Section order is fixed. |
| `instructions/written_language_instructions.md` | Writing standards applied to everything the agents write. |
| `ORCHESTRATION.md` | Options, slots, exit codes, state file schema, cost, and limits. |
| `discussions/` | Created on first run. One record and one advisory per topic. |
| `meta/` | Discussions about this repository itself, kept out of the advisory corpus. |

## Usage

Ask a new topic:

```bash
./orchestrate.sh --topic <slug> --subject "<the question>" --rounds 3
```

State the subject as the question you want answered, with the context that constrains it. "What
should we do about X, given Y" is a subject. "X" is not: the analyst will guess what you wanted to
know, and the guess lands in the advisory as an unstated assumption.

Continue where a run stopped:

```bash
./orchestrate.sh --topic <slug> --rounds 3
```

Discuss the repository itself, keeping it out of the advisory corpus:

```bash
./orchestrate.sh --topic <slug> --dir meta --subject "..." --rounds 3
```

See the prompts without spending anything:

```bash
./orchestrate.sh --topic <slug> --subject "..." --dry-run
```

By default the analyst is Claude Code and the challenger is GitHub Copilot CLI. Either role can run
on either interface, and both can run on the same one. Pin the models: `COPILOT_MODEL` defaults to
`auto`, which lets a router change the model between turns. `ORCHESTRATION.md` covers slots, roles,
and the rest of the options.

`--rounds` defaults to 3: a recommendation, an attack, and a revision. Extend afterwards if the
recommendation is still moving; the state file makes a later run continue where the previous one
stopped.

## Turns and Closure

A discussion advances in turns, not on a clock. One invocation produces one contribution and then
stops. Nothing polls, nothing waits, and an idle discussion costs nothing.

The intended ending is convergence: a recommendation is on the record and the challenger has either
accepted it or has a dissent to file rather than an objection to raise. A discussion also closes when
a participant has nothing substantive to add, or when the turn budget runs out. Repetition is not
continuation.

A run that hits the round cap has not converged, and its advisory carries more open questions. The
final turn is still required to state a recommendation. An exhausted budget is not a reason to
withhold one.

## Scope

This is a method and a script, not an application or a service. It produces written advice on one
stated topic at a time.

It suits questions where the answer is contestable and the cost of being wrong is real: which
approach to take, what a change will cost, what is worth preparing for. It does not suit questions
with a checkable answer, where one search settles it more cheaply than two agents arguing.

What it does not do:

- It does not verify facts. Confidence tags and citations make claims easier to audit. They do not
  make them true, and checking the ones that matter remains yours.
- It does not track work. An advisory names actions and preconditions. Assigning, doing, and
  approving them happens elsewhere.
- It does not measure whether the advice was any good. The state file records what a run cost, not
  what it was worth. That judgement is yours, and it is the only one that matters.
