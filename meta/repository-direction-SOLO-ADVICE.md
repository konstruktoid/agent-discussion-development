Claude Opus 5 (claude-opus-5), 2026-08-08: Advisory on repository direction, produced by a single agent
working alone. No discussion record: this advisory replaces one.

## Recommendation

Shrink the method and spend twelve months on evidence rather than machinery. Cut the default `--rounds`
from 3 to 1 (`orchestrate.sh:60`), add a solo mode, build a script that checks an advisory's citations
mechanically, then run three questions the owner needs answered on both arms. The user is the owner
alone: no `LICENSE` file exists. The class of question where this beats asking one model once is narrow:
advice resting on a few checkable external facts, where the failure mode is a confident, well-written,
wrong citation. Not open strategy, where the challenger has nothing to check, and not lookup, which
`README.md:166` excludes. Decide on one observable: whether any advisory changed an action the owner
would otherwise have taken.

Weakest claim: that the corpus is evidence about this format. `[Likely]` at best. Three of the four
records are the repository discussing itself, and the one run under these roles had the analyst's
`WebSearch`, `WebFetch`, and `Bash` calls denied on every turn (`ORCHESTRATION.md:315-321`).

## Actions

1. **Read the matched pair you now have, and record its confound.** First step: append a state row for
   this solo session with the cost your client reports, then read `meta/repository-direction-ADVICE.md`
   beside this file. Effort: hours. Precondition: none. The orchestrated arm ran before `ae01f11` gave
   the analyst its research tools, so a solo win reflects that defect.
2. **Cut the default rounds to 1.** First step: change `ROUNDS=3` at `orchestrate.sh:60`, revise
   `README.md:141-144`. Effort: hours. Precondition: none. Rounds 2 and 3 of `meta/repository-future.md`
   cost 0.9469315 and 1.0032429 United States dollars against 0.5006405 for round 1, and falsified no
   analyst claim (`meta/.state/repository-future.tsv`).
3. **Write `check-citations.sh` as a separate script.** First step: extract every URL, path, and figure
   from a `-ADVICE.md` and assert each resolves. Effort: days. Precondition: none. Nothing verifies a
   citation today (`ORCHESTRATION.md:332-334`).
4. **Add a solo mode.** First step: a flag running one analyst session against `templates/ADVICE.md`
   with no record and no dissent, writing a state row. Effort: hours. Precondition: action 2.
5. **Run three real topics on both arms**, of the class `README.md:164-166` names. First step: write the
   subjects. Effort: weeks, mostly reading. Precondition: actions 3 and 4.

## Options Considered

| Option | Why it lost |
|--------|-------------|
| Keep three rounds, scale to many topics | Later rounds converge by acceptance, not falsification (`meta/repository-future.md:35,51,53`); all four corrections at line 67 came from the analyst itself. |
| The falsification-rate experiment at `meta/repository-future.md:67` | Its three-arm design is unrunnable (line 57), its endpoint needs a model judge, and n would be three. |
| A third slot; a Python rewrite | `ORCHESTRATION.md:336-338,346-351` conditions both on a third participant, a per-turn budget, or extended reporting. All three are cut. |
| Build for other users | No `LICENSE` exists. Adding one takes five minutes once action 5 pays off. |
| Parallel subagents instead of debate | Its result is for breadth-first decomposition, which does not fit one shared record. |

## Trends and Horizon

### Now

No multi-agent advantage survives matched compute on checkable tasks. Single agents match or beat five
multi-agent architectures at held reasoning tokens (Tran and Kiela, arXiv:2604.02460, 2 April 2026);
automatic systems underperform chain-of-thought with self-consistency at up to ten times the cost
(Jwalapuram and others, arXiv:2606.13003, 11 June 2026); debate shows 85.5 percent modal adoption under
conformity at 2.1 to 3.4 times the tokens of isolated self-correction (Bertalanič and Fortuna,
arXiv:2605.00914, 29 April 2026). All three use verifiable benchmarks with voting, so they remove the
prior that debate helps rather than refuting this design.

Context separation has a measured, small effect: 28.6 percent F1 for fresh-session review against 24.6
percent same-session over 360 reviews with 150 injected errors, p=0.008, d=0.52, a second same-session
review adding nothing (Song, arXiv:2603.12123, 12 March 2026). It is the only mechanism here a
controlled study supports, and it argues for two sessions, not eight.

Over 60 percent of 1,600 news-source queries returned incorrect citations across eight systems (Tow
Center, 14 March 2025). Action 3 targets that failure.

### Near, three to twelve months

The productized pattern is parallel decomposition, not adversarial review: a multi-agent system beat
single-agent Claude Opus 4 by 90.2 percent on an internal breadth-first evaluation at fifteen times
chat tokens, while the same post excludes domains where all agents share one context (Anthropic, 13
June 2025). A debate over one shared record is that excluded case.

### Speculative

An assistant ships a user-visible adversarial pass over its own answer, making this script redundant.
`[Guessing]`; no vendor has announced one. Tripwire: a published error-detection delta for a shipped
challenge-this-answer feature.

Per-invocation cost falls until the round count stops mattering. Tripwire: a Claude slot turn in
`meta/.state/` below 0.10 United States dollars at comparable input tokens.

## What Would Change This

- A real topic in which the challenger falsifies a claim the owner would have acted on. Rounds are then
  worth restoring.
- `check-citations.sh` finding no broken citations in the existing advisories, meaning citation checking
  is not the binding failure.
- A controlled study of adversarial review on non-verifiable advice rather than benchmark answers.
- Reading time binding before cost does: at an hour per topic, three topics a year is the ceiling
  whatever the price.

## Self-Attack

Objections I raised against my own draft and did not resolve.

- **The pair cannot settle what it appears to.** The arms differ in tool access, model, prompt, and
  date. Action 1 records the confound; removing it needs a fresh orchestrated run.
- **I cut the experiment that would answer the general question.** Three pairs judged by the owner are
  unblinded and interested: that settles whether this is worth the owner's money, not whether the method
  works.
- **My central evidence is one unreviewed preprint.** arXiv:2603.12123 is single-author, measures
  injected-error detection rather than advice quality, and both arms miss over 70 percent of errors.
- **"The challenger falsified nothing" is narrower than it sounds.** It holds for
  `meta/repository-future.md`. At `meta/repository-purpose.md:28` the challenger's centrality objection
  changed the metric, conceded at lines 34 and 38.
- **One round leaves nobody to test the analyst's revision.** I accept that on cost grounds and cannot
  show the loss is small.

## Corrections During the Discussion

- **Claim:** the orchestrated format costs six times a solo advisory. **Refuted by:** no solo cost
  exists in `meta/.state/`, and the stand-in closing-turn figures exclude research iterations, the cost
  driver per `ORCHESTRATION.md:290-292`. **Correction:** withdrawn; action 1 produces the figure.
- **Claim:** self-consistent errors overlap across model families only 9.6 percent of the time,
  supporting cross-family pairing. **Refuted by:** the figure is absent from arXiv:2505.17656 and
  appears only in a search summary of it. **Correction:** dropped; the cross-family case is uncited.
- **Claim:** the challenger contributes nothing. **Refuted by:** `meta/repository-purpose.md:34,38`.
  **Correction:** narrowed to the rate stated above.
- **Claim:** the value comes from role asymmetry. **Refuted by:** in both records the artifact-checking
  hits came from whichever participant held retrieval, and the roles inverted when that participant
  changed (`ORCHESTRATION.md:315-321`). **Correction:** attributed instead to retrieval plus context
  separation, hence action 3.

## Open Questions

Blocking: what a solo advisory costs on this account. Action 1 answers it in minutes.

Not blocking: whether AI units vary with turn work within a fixed model (`meta/repository-future.md:69`);
whether a different-family reviewer beats a same-family one, which the cited literature does not
separate.

## Sources

- Repository, inspected 2026-08-08: `orchestrate.sh:60`, `ORCHESTRATION.md:290-292,315-321,332-334,336-338,346-351`, `README.md:141-144,164-166`, `meta/repository-future.md:35,51,53,57,67,69`, `meta/repository-purpose.md:28,34,38`, `meta/.state/repository-future.tsv`, `meta/.state/usage-capture-test.tsv`, commit `ae01f11`, `wc -l orchestrate.sh` returning 1107, and the absence of a `LICENSE` file.
- Tran, D. and Kiela, D., "Single-Agent LLMs Outperform Multi-Agent Systems on Multi-Hop Reasoning Under Equal Thinking Token Budgets", arXiv:2604.02460, 2 April 2026. https://arxiv.org/abs/2604.02460
- Jwalapuram, P. and others, "The Illusion of Multi-Agent Advantage", arXiv:2606.13003, 11 June 2026. https://arxiv.org/abs/2606.13003
- Song, T.-E., "Cross-Context Review: Improving LLM Output Quality by Separating Production and Review Sessions", arXiv:2603.12123, 12 March 2026. https://arxiv.org/abs/2603.12123
- Bertalanič, B. and Fortuna, C., "The Cost of Consensus: Isolated Self-Correction Prevails Over Unguided Homogeneous Multi-Agent Debate", arXiv:2605.00914, 29 April 2026. https://arxiv.org/abs/2605.00914
- Tan, H. and others, "Too Consistent to Detect: A Study of Self-Consistent Errors in LLMs", arXiv:2505.17656, 23 May 2025. https://arxiv.org/abs/2505.17656 Cited only for a claim withdrawn above.
- Anthropic, "How we built our multi-agent research system", 13 June 2025. https://www.anthropic.com/engineering/multi-agent-research-system
- Tow Center for Digital Journalism, AI search citation accuracy study, 14 March 2025, reported by Nieman Journalism Lab. https://www.niemanlab.org/2025/03/ai-search-engines-fail-to-produce-accurate-citations-in-over-60-of-tests-according-to-new-tow-center-study/
