# Meta Discussions

Discussions about this repository itself, produced by the analyst and challenger format and the one
before it. `advise.py` replaced both in December 2026. The records are kept as evidence and are not
updated. They cite `orchestrate.sh`, `DISCUSSION-PROMPT.md`, and the earlier role files, which are in
the history at commit `a70bf45`.

## Corrections

Checked on 2026-12-19. Both errors are in the records below, and neither participant caught them.

- **The 9.6 per cent figure is real.** `repository-direction-SOLO-ADVICE.md` withdrew it as absent
  from arXiv:2505.17656, and `arm-comparison.md` cited that withdrawal as a session catching its own
  fabrication. The figure is in section 4 of the paper: 9.6 per cent of the questions on which
  Qwen2.5-14B made self-consistent errors led Llama3.1-70B to the same errors. The correction was
  wrong, and the finding built on it does not stand.
- **The context separation result was revised.** The records cite arXiv:2603.12123 for fresh-session
  review beating same-session review, 28.6 against 24.6 per cent F1, p equal to 0.008. Version 2,
  dated 2026-10-01, reports 28.6 against 27.1 per cent, p equal to 0.26, and attributes the earlier
  advantage to one run.
- **AI units appear to be convertible.** GitHub's SDK documentation describes `totalNanoAiu` as the AI
  credit cost, and its billing documentation prices a credit at 0.01 United States dollars. On that
  basis the first orchestrated run cost about 6.42 United States dollars against 8.03 for the solo run.

## Contents

`repository-direction.md` and `repository-direction-ADVICE.md`, dated 2026-08-07, are the first
output of the analyst and challenger format. Read the advisory with one caveat: the analyst's
`WebSearch`, `WebFetch`, and `Bash` calls were refused by the permission layer on every turn, which
the advisory discloses at its end. Every external claim in it came from the challenger, and the
analyst recorded accepting the challenger's commit figures on report rather than on its own
inspection. `orchestrate.sh` now passes `--allowedTools WebSearch WebFetch Bash`, so the rerun below
does not have that defect. The recommendation was reached under it.

`repository-direction-SOLO-ADVICE.md`, dated 2026-08-08, answers the same subject in one session
under the same template, with no challenger and no permission defect. `arm-comparison.md` sets the
two side by side and states what the pair does and does not establish: the arms differ in tool
access as well as in shape, so the comparison does not measure orchestration.

`repository-direction-rerun.md` and `repository-direction-rerun-ADVICE.md`, dated 2026-08-08, are the
orchestrated arm run again under the current commit, which is what a matched pair requires. Its
analyst was instructed not to read the earlier records and disclosed in its first paragraph that a
`grep` across the repository showed it part of them anyway. Both the record and the advisory say so
at the top: treat it as a second opinion rather than as an independent replication, and do not score
it against the earlier arm. `arm-comparison.md` therefore still describes the pair it was written
about, and the clean comparison it asks for does not exist.

The other three records predate the analyst and challenger roles. They ran under the earlier format,
in which both participants received identical adversarial rules and the closing turn produced a
`-SUMMARY.md` rather than an advisory. They are kept because they document how the method reached
its current form, and because the cost figures in `.state/` are the only measurements of the harness
that exist.

| Record | Subject |
|--------|---------|
| `repository-direction.md` | What this repository should become over the next twelve months. The first run of the current format. |
| `repository-direction-rerun.md` | The same subject, rerun under the current commit with the analyst able to retrieve. |
| `arm-comparison.md` | Not a discussion. The orchestrated arm measured against the solo arm, and the confound between them. |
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
