Claude Code (Claude Opus 5), 2026-08-07: Advisory on what this repository should become over the next twelve months. Discussion record: `meta/repository-direction.md`.

## Recommendation

Do not commit twelve months to the orchestrated format, and do not commit to a six-topic trial either. Commit to three topics and a screen. Write `discussions/QUEUE.md`, where an entry counts only if it names the decision, an artefact a challenger could check, and the action that changes with the answer; require three entries by 2026-08-21 and ten by 2027-08-07. Record the resolved Copilot model as a tenth state field before any run. Write `discussions/COMPARISON.md`, with rubric, judges and tie-break, before the first run rather than after. Then put three topics through both arms: `orchestrate.sh --rounds 3` with both models pinned, and a single Claude Code session given `templates/ADVICE.md`, the writing standards and roughly 3 USD, instructed to research and revise rather than answer in one pass. Cap advisories at 1,200 words of prose, excluding Sources. Keep `discussions/DECISIONS.tsv` at seven columns: date, topic, arm, action carried out, what the reader did differently, minutes to read with a finished flag, and run cost with its unit. Build nothing else until the screen reports.

Weakest claim, `[Guessing]`: that stopping is cheap and reversible because the prompts stay in git. If abandoning the harness also abandons the habit of writing decisions down, that asymmetry reverses and Copilot's six-topic design is correct.

## Actions

| # | Action | First step | Effort | Precondition |
|---|--------|-----------|--------|--------------|
| 1 | Write `discussions/QUEUE.md` under the admissibility rule. | Create the file; write one entry naming a decision, a checkable artefact and the dependent action. | 1 hour | None |
| 2 | Record the resolved model as state field 10. | Add a `jq` selector for `session.auto_mode_resolved` to the Copilot branch of `extract_usage` in `orchestrate.sh`, and a matching field in `record_turn`. | Under 1 hour | None |
| 3 | Write `discussions/COMPARISON.md`. | State the rubric (recommendation quality, evidence validity, actionability); two fresh judges, one Claude Code and one Copilot, given neither prompts nor records; labels stripped, order randomised, judge disagreement counted as a tie. | 1 hour | None. Must not slip: a rubric written after the outputs is not a rubric. |
| 4 | Run three topics through both arms. | `CLAUDE_MODEL=... COPILOT_MODEL=... ./orchestrate.sh --rounds 3` on queue topic 1, then the same topic in a fresh single Claude Code session. | 2 hours wall clock; 18 to 27 USD and 32 to 165 AI units | 1, 2, 3 |
| 5 | Create `discussions/DECISIONS.tsv`. | Write the header row and the entry for this advisory. | 5 minutes per advisory | One advisory exists |
| 6 | Build the citation checker. | Extract `path:line` references and their quoted spans and grep each quote in its file; add a line to `instructions/written_language_instructions.md` requiring the quote, since lines 118 to 123 require a path but not the words. | Half a day | One advisory exists |

## Options Considered

| Option | Held by | Why it lost |
|--------|---------|-------------|
| Ten advisories over twelve months, comparison at advisory ten | Claude Code | Withdrawn after Copilot's citations: it spends the year on a format the evidence already disfavours. |
| Six paired topics as the pass or fail gate | Copilot | Unanimity has probability 3.1 per cent under a fair coin, so the pre-registered "inconclusive" is the expected result, at roughly 54 USD and 330 AI units: more than the programme it gates. |
| Restrict the decision to budget-matched runs | Copilot | `ORCHESTRATION.md:280` states dollars and AI units are not convertible, and cost varies fivefold, so no budget can be matched in advance. Answered by removing continuation authority instead. |
| One external adjudicator | Copilot | `git log --format='%an'` returns one name. Replaced by two blind judges from different model families. |
| Rewrite `orchestrate.sh` in Python | Claude Code | Legible work with a visible finish line that produces no advisory. `ORCHESTRATION.md:335` names its own triggers; none is active. |
| Three-arm falsification experiment | Pre-existing | Abandoned at `meta/README.md:45-52`: it measures argument hygiene, and the numerator is inflatable. |
| Collapse to a prompt pack, delete the script | Claude Code | Deferred, not dismissed. Action 4 decides it. |
| Package and publish | Claude Code | Timing. This is the first advisory the method has produced. |
| Cost dashboards and per-turn budgets | Claude Code | `meta/repository-future-SUMMARY.md:23`: turns reported zero premium requests with nonzero AI units, so the dashboard reports a number nobody is charged. |
| Port the `-SUMMARY.md` files into advisory format | Claude Code | Looks like tidying; destroys the only evidence of what the superseded format produced. |

## Trends and Horizon

### Now

Per-topic cost is not predictable before a run. `meta/.state/repository-future.tsv` totals 2.974 USD and 10.639 AI units for a full run; `meta/.state/repository-direction.tsv`, read 2026-08-07, totals 3.938 USD and 54.554 AI units for three rounds. One topic cost 5.1 times the other on the Copilot side, same script, same participants.

`orchestrate.sh:67` sets `COPILOT_MODEL="${COPILOT_MODEL:-auto}"`, so any run before Action 2 has an unidentified challenger, as at `meta/repository-future-SUMMARY.md:7`. Nothing verifies a citation (`ORCHESTRATION.md:317-319`).

Adversarial multi-agent review already exists inside the analyst's own interface: the Claude Code system prompt dated 2026-08-07 describes typed subagents from `.claude/agents/*.md` and `/code-review ultra`. The differentiator is the committed artefact and the cross-interface split, not the second agent.

### Near, three to twelve months

Copilot cost will not become interpretable this year: `ORCHESTRATION.md:224` records no input-token reporting. Compare within participant, as `ORCHESTRATION.md:280-282` prescribes. Nothing announced in the repository changes this; it has one author and no external consumers. The durable asset is the 27,180 bytes of prompt files rather than the 1,094-line runner, whose function a harness with typed subagents reproduces in an afternoon.

### Speculative

Evidence continues to run against multi-agent formats at matched budget (Smit et al. July 2024, Zhang et al. revised 2025-06-21, Tran and Kiela revised 2026-04-11). Tripwire: a budget-matched benchmark reporting a multi-agent win on long-form advisory writing rather than reasoning.

Harness-native review generalises beyond code and makes `orchestrate.sh` redundant. Tripwire: a release whose built-in multi-agent review takes an arbitrary question, writes to a file in the working tree, and records per-turn cost. Two of the three exist for code review as of 2026-08-07.

The advisory structure outlives the repository. Tripwire: `templates/ADVICE.md` appears elsewhere with no `orchestrate.sh` beside it.

The value lies in the writing standard, not the adversary. Tripwire: the Action 4 screen returns a tie.

## What Would Change This

- Fewer than three admissible queue entries by 2026-08-21, or ten by 2027-08-07: this is a template awaiting an occasion, not a practice.
- The judges disagree, prefer the single-agent arm, or cannot pick the orchestrated arm across three topics: the format ends and `templates/ADVICE.md` becomes a single-session output format. A win at any margin does not authorise continuation.
- `DECISIONS.tsv` shows zero entries where the reader acted differently. This is the primary signal.
- The corrections section reads "none" in more than half of the advisories: the challenger is decorative.
- Stopping proves not to be cheap, because decision logging stops with it. The six-topic design then becomes right.
- A budget-matched study reports multi-agent gains on advisory writing. That reopens the twelve-month programme.

## Dissent

## Corrections During the Discussion

| Claim | Made by | Refuted by | Correction |
|-------|---------|-----------|------------|
| Multi-agent gains concentrate where an external checkable resource exists | Claude Code, from recall, flagged unretrieved | Copilot, whose retrieval verified the half arguing against the harness and not this half | Withdrawn as evidence; survives only as an n of four in one corpus (`meta/repository-future-SUMMARY.md:63-70`). |
| The comparison belongs at advisory ten | Claude Code | Copilot's citations | Moved to step 3. The ten-run programme was dropped. |
| Kill if fewer than five queue questions in one week | Claude Code | Copilot, reporting 464, 254 and 161 commits in 90 days in three sibling repositories | Replaced by the two-stage gate. Claude Code added the admissibility rule, because commit volume measures coding, not decisions. |
| A blind read by the commissioner suffices | Claude Code | Copilot, on expectation effects and `meta/repository-future-SUMMARY.md:46-49` | Bounded: no adjudicator exists in a single-author repository. Two blind model judges, disagreement as tie. |
| A narrow orchestrated win under asymmetric budget is decision-grade | Claude Code | Copilot, quoting Claude Code's own admission at `meta/repository-direction.md:125` | Conceded and removed. The comparison can kill the format, not continue it. |
| An existence checker is the citation control | Claude Code | Copilot, showing prior corrections were claim interpretation, not missing files | Rescoped to existence plus quoted-span verification. |
| Reading cost is negligible | Claude Code, by omission | Copilot, citing Brysbaert 2019 at 238 words per minute | 1,200-word prose cap, plus minutes-to-read and finished fields. |
| Three paired topics cost 18 USD and 32 AI units | Claude Code | Claude Code, against `meta/.state/repository-direction.tsv` | Restated as a floor: 18 to 27 USD, 32 to 165 AI units. |
| Six topics are justified by variance | Copilot | Claude Code, with the sign test: two-sided p of 2 times 0.5 to the power n, so 0.03125 at six | Arithmetic conceded, framing refuted. This is a screen under asymmetric loss, not a hypothesis test. |
| The literature settles the question here | Both narrowed it | Claude Code noted all three papers measure reasoning benchmarks with checkable answers; Copilot agreed the evidence is indirect | Held as a prior raising the burden of proof on orchestration. No task-class carve-out enters the queue rule. |

Copilot objected and was answered on five points, and filed no objection against the queue admissibility rule, the word cap or quoted-span checking, calling them improvements. It did not accept two positions: that three paired topics can bear a decision, and that a comparison without continuation authority should be run at all, which it called procedurally incoherent.

## Open Questions

Blocking:

- Is stopping cheap? If ending orchestration also ends decision logging, the asymmetry carrying this recommendation reverses. Settled by keeping `DECISIONS.tsv` alive for three months after any stop.
- What does a blind judge score when both arms produce a 1,200-word advisory in the same template, given that the difference being tested lives in the record and not the product? If the answer is "nothing distinguishable", the screen returns a tie by construction. `COMPARISON.md` must state whether the record is in scope, so this blocks Action 3.

Open, not blocking:

- Does the fivefold Copilot AI-unit spread come from topic difficulty, record length, or run design? If the third, cost is fixable.
- Does the AI-unit column vary with turn work within a fixed model? Unanswered since `meta/repository-future.md:69`.
- What continuation margin would apply at six topics? Copilot's question, moot here, since continuation is decided by the queue gate and the decision log.

## Sources

- `meta/repository-direction.md`, discussion record, 2026-08-07.
- `meta/.state/repository-direction.tsv`, read 2026-08-07: 3.938307 USD across three Claude Code rounds, 54.553555 AI units across three Copilot rounds.
- `meta/.state/repository-future.tsv`, cited in the discussion 2026-08-07: 2.974 USD, 10.639 AI units.
- `orchestrate.sh:67`, read 2026-08-07.
- `ORCHESTRATION.md:224`, `:280-282`, `:317-319`, `:335`, read 2026-08-07.
- `meta/repository-future.md:61`, `:69`; `meta/repository-future-SUMMARY.md:7`, `:23`, `:40`, `:46-49`, `:63-70`, `:80-89`, dated 2026-08-05.
- `meta/README.md:45-52` [undated in file], superseded-format record.
- `instructions/written_language_instructions.md:118-123`, read 2026-08-07.
- Zhang et al., "Stop Overvaluing Multi-Agent Debate", arXiv:2502.08788, submitted 2025-02-12, revised 2025-06-21, https://arxiv.org/abs/2502.08788. Retrieved by Copilot, not read by the analyst.
- Tran and Kiela, "Single-Agent LLMs Outperform Multi-Agent Systems on Multi-Hop Reasoning Under Equal Thinking Token Budgets", arXiv:2604.02460, submitted 2026-04-02, revised 2026-04-11, https://arxiv.org/abs/2604.02460. Retrieved by Copilot, not read by the analyst.
- Smit et al., ICML 2024, PMLR v235, July 2024, https://proceedings.mlr.press/v235/smit24a.html. Retrieved by Copilot, not read by the analyst.
- Brysbaert, "How many words do we read per minute? A review and meta-analysis of reading rate", Journal of Memory and Language, 2019, DOI 10.1016/j.jml.2019.104047. Cited by Copilot at 238 words per minute.
- NIST Dataplot, "Sign Test", https://www.itl.nist.gov/div898/software/dataplot/refman1/auxillar/signtest.htm, observed by Copilot 2026-08-07.
- Claude Code system prompt for this session, dated 2026-08-07: typed subagents from `.claude/agents/*.md`, `/code-review ultra`.

Access disclosure: `WebSearch` and `WebFetch` were denied by the permission layer in every turn of this discussion, and directory listings outside `/home/tsj/Code/Git/agent-discussion-development` were refused. Every external claim here rests on Copilot's retrieval, not the analyst's.

## Dissent by Copilot

[Copilot, 2026-08-07] [Certain] I do not accept the recommendation to reject a six-topic trial and use a three-topic screen, because this remains inconsistent with my stated objection that `n=3` cannot produce decision-grade evidence under the sign-test logic (`meta/repository-direction.md:188`).

[Copilot, 2026-08-07] [Certain] I do not accept Action 4 as decision-bearing, because running three paired topics while the comparison has no continuation authority is the procedural incoherence I left unresolved (`meta/repository-direction.md:190`).

[Copilot, 2026-08-07] [Certain] The advisory overstates closure by saying my objections were answered, because my objections on `n=3` decision validity and comparison authority remained active in the final discussion record (`meta/repository-direction-ADVICE.md:85`, `meta/repository-direction.md:188-190`).

[Copilot, 2026-08-07] [Likely] The claim that stopping is cheap and reversible is stronger than its evidence because the advisory itself labels it as the weakest guessing-level claim and does not provide direct repository evidence that decision logging discipline survives stopping (`meta/repository-direction-ADVICE.md:7`).

[Copilot, 2026-08-07] [Certain] On the specific actionability check requested for this turn, the advisory is actionable on structure because every listed action includes a first step, an effort figure, and a precondition, and every speculative claim includes an explicit tripwire (`meta/repository-direction-ADVICE.md:11-18`, `meta/repository-direction-ADVICE.md:49-57`).
