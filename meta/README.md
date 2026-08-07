# Meta Discussions

Discussions about this repository itself, kept out of `discussions/` so the advisory corpus holds
only advice on real topics.

Run one with `--dir meta`:

```bash
./orchestrate.sh --topic harness-cost --dir meta \
  --subject "What does a six-round run cost, and which turn should be cut first?" --rounds 3
```

## Contents

The three records here predate the analyst and challenger roles. They ran under the earlier format,
in which both participants received identical adversarial rules and the closing turn produced a
`-SUMMARY.md` rather than an advisory. They are kept because they document how the method reached
its current form, and because the cost figures in `.state/` are the only measurements of the harness
that exist.

| Record | Subject |
|--------|---------|
| `repository-purpose.md` | What the method is for. |
| `repository-future.md` | Whether the method earns its cost, and how that would be measured. |
| `usage-capture-test.md` | A short run made to confirm the per-turn cost capture worked. |

## What They Established That Still Holds

`repository-future.md` produced findings that carry over to the current format:

- Cost is driven by invocation count multiplied by tool-use iterations per invocation, not by the
  length of the discussion record. A 5,801-byte record accounted for under two percent of one turn's
  input tokens.
- The closing turn is the most expensive in the corpus: 177,140 input tokens for a 5,801-byte
  record. It remains the first place to look if a run costs too much.
- `COPILOT_MODEL=auto` lets a router change the model between turns. One discussion ran on
  `claude-haiku-4.5` for round 1 and `gpt-5.4-mini` afterwards while the record's first line named a
  single model throughout. Pin the model.
- Copilot reports AI units and Claude Code reports United States dollars, with no conversion between
  them. AI units are not the billing quantity: turns recording zero premium requests still carried
  nonzero AIU. Compare a participant against itself, never against the other.

## What Was Superseded

Those discussions were converging on a three-arm experiment to measure whether cross-family turns
surface more falsifications than a single session. That design is not the repository's purpose and
is not scheduled. Its endpoint, falsification rate, measures argument hygiene rather than whether the
advice was worth having.

If the method is measured, the endpoint should be whether an advisory changed a decision or produced
an action the reader carried out. `orchestrate.sh` cannot observe either, so that measurement belongs
to the reader and not to the harness.
