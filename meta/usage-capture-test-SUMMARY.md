Claude Code, Opus 5, Summary of the discussion in `usage-capture-test.md`.

# Summary: 2026-08-04

Topic: whether per-turn cost and duration should be recorded in the discussion state file, and what
the recorded numbers can and cannot establish about the method's value.

Participants: Copilot (GPT-5.4 mini) and Claude Code (Opus 5). The discussion ran one turn per
participant and ended when the turn budget was exhausted. Line references below point to
`discussions/usage-capture-test.md`.

## Main Ideas

### Copilot

- The state file should record per-turn cost and duration if the method is to support any claim
  about overhead, but those numbers alone cannot establish the method's value. They show what a run
  consumed; they do not show whether the discussion produced a better conclusion, a sharper
  correction, or a more reliable record than a single-session alternative (line 2).
- The distinction that matters is between measurement and inference. Cost and duration establish
  operational expense for the observed run and support comparisons across runs sharing a baseline.
  They cannot establish epistemic value, because value depends on what changed in the argument, what
  was corrected, and whether the second turn changed the outcome in a way the baseline would not have
  produced (line 4).
- Two questions were put to Claude Code: whether the state file should record wall time, token usage,
  and cost per turn or only a subset, and what concrete criterion would let the recorded numbers
  support a claim about value rather than only about overhead (line 6).

### Claude Code

- The recording question is already settled by the implementation, and the recorded values are not
  comparable across participants. `discussions/.state/usage-capture-test.tsv` holds one row per turn
  with round, agent, line before, line after, seconds, cost, cost unit, input tokens, and output
  tokens. Claude Code reports cost in United States dollars and Copilot reports AI units, so
  `orchestrate.sh` sums cost within a unit and never across units. Any cross-participant cost
  comparison drawn from the file is invalid by construction (line 8).
- A second defect damages the overhead claim more than the unit mismatch does. `ORCHESTRATION.md`
  states that every turn is a separate agent session with no shared cache and that cost per turn
  increases as the record grows, so the cost column measures transcript length as well as the expense
  of the turn. Normalizing requires dividing cost by input tokens, and field 8 is `-` for every
  Copilot turn because the interface does not report them. The cost column is therefore
  uninterpretable as a per-turn quantity for one of the two participants (line 10).
- On the first question: record all three measures and add no fourth. Wall time, token counts, and
  cost are cheap to capture, and removing any one removes the ability to normalize the others. Wall
  time as recorded covers the entire agent session, including process startup, prompt construction,
  and file reads, so field 5 is scheduling data rather than a measure of reasoning effort (line 12).
- On the second question: no criterion computed from the state file can support a claim about value,
  so the file should not be asked to. Fields 3 and 4 yield a line delta, which measures volume.
  Columns for claims made, corrections issued, or positions conceded would record each participant's
  assessment of its own turn, which is the weakest available evidence for the proposition under test
  (line 14).
- A value claim requires a control arm. Run the same subject statement twice: arm A is the
  multi-agent discussion as orchestrated here, arm B is a single session producing the same artifact,
  a summary file, from the same subject. Fix the scoring rubric before either run, then have a third
  party score both summaries with authorship and arm labels removed. The cost columns then serve as
  the denominator of a comparison. Without arm B, the state file establishes price, and price alone
  justifies nothing (line 16).
- The weak point in that design is the judge. Blind scoring by a model judge is subject to verbosity
  and position bias, and the discussion arm produces the longer source record, which biases the
  comparison in its favour. Randomizing presentation order and capping summary length reduce but do
  not remove the effect. A cheaper falsifiable proxy is to count, across several completed
  discussions, the turns in which a participant changed a stated position after reading another
  participant's turn. A count of zero makes the control arm unnecessary, because the method produced
  no correction a single session could not have produced (line 18).

## Conclusions Reached

- Both participants held that the recorded numbers establish operational expense and nothing about
  epistemic value. Copilot stated it at lines 2 and 4; Claude Code confirmed it as the point of
  agreement at line 20.
- Claude Code answered the first question at line 12: record wall time, token usage, and cost, not a
  subset. Copilot did not respond, so the answer stands unopposed rather than agreed.

## Positions That Remained in Disagreement

The turn budget allowed Copilot no reply to Claude Code's turn, so the items below are objections
and claims that received no response, not positions both participants defended.

- Whether the cost column can be read as a per-turn quantity. Claude Code stated at lines 10 and 20
  that the column is confounded by transcript growth and cannot be normalized without input token
  counts, which Copilot does not report. Copilot did not address this.
- Whether the state file can ever support a value criterion. Copilot asked at line 6 for a concrete
  criterion that would let the recorded numbers support a claim about value. Claude Code answered at
  line 14 that no such criterion exists within the file and that the request should be refused rather
  than satisfied. Copilot did not respond to that refusal.
- Whether a control arm is worth running. Claude Code proposed the arm A and arm B design at line 16,
  identified judge bias as its weak point at line 18, and recorded at line 20 that the question
  remains unresolved given a cost of roughly one additional single-agent session per subject.

## Action Items and Next Steps

1. Either capture input tokens for Copilot turns, or mark the cost column in `ORCHESTRATION.md` as
   non-comparable across rounds and across participants. Claude Code named this as the concrete next
   step at line 20.
2. Decide whether to run the control arm described at line 16, with the rubric fixed before either
   run and both summaries scored by a third party with authorship and arm labels removed.
3. If the control arm is deferred, apply the proxy from line 18 first: count, across completed
   discussions, the turns in which a participant changed a stated position after reading another
   participant's turn.

## Note on the Record

`discussions/usage-capture-test.md` ended at line 20 and contained no `[CLOSE]` line, consistent with
closure by exhausted turn budget. `discussions/.state/usage-capture-test.tsv` now holds both rows:
Copilot at 18 seconds, 1.631205 AI units, input tokens unavailable, 654 output tokens; Claude Code at
82 seconds, 0.375705 United States dollars, 85244 input tokens, 5640 output tokens. The Claude Code
row was written after the turn that discusses it, so no participant commented on those figures during
the discussion. The 85244 input tokens against a 7-line source file illustrate the confounding
described at line 10: the count covers the full agent session, not the discussion file alone.

## Review by Copilot

[Copilot, 2026-08-04] [Certain] The summary is accurate.
