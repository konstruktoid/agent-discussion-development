# Agent Discussion Development

Put an open question to several models. Each researches it alone, the evidence is checked, each
tries once to disprove the others' load-bearing claims, each answers the disproofs of its own claims
once, and you get a forecast, a suggestion, or both, with the disagreement left visible.

For a concrete decision with criteria you can write down, `run` produces a single advisory that two
reviewers have read blind.

## Ask

```bash
./advise.py ask "What is the future of Linux security?" \
  --with claude:opus --with copilot:MODEL_A --with copilot:MODEL_B \
  --context ../ansible-collection-hardening
```

| Step | Done by | Output |
|------|---------|--------|
| 1. Frame | The first model, with web access | `frame.json`: whether the question's premise holds, the benchmarks the question names, 3 to 5 sub-questions and, for a forecast, 5 to 10 yes-or-no predictions, each with a date, a resolution source, and a comparison class, or the reason the forecast is skipped when the reader controls the outcome. You accept it or edit it. |
| 2. Independent | Each model alone, with web access, no shell | `pN/position.md`, `pN/claims.json`, and `pN/initial.json` with a probability and the model's own base rate per prediction as a count (`0 of 5`), backed by one of its claims that has a source or a command, or `none_found` with a reason, and any prediction it found already settled. When the frame names benchmarks, each setting a position proposes states per benchmark whether it is required, with a load-bearing, sourced claim, the edition checked, and whether the evidence is the benchmark's own text or a ComplianceAsCode mapping of it. It also gives a claim about how it combines with what the collection already sets, and what each distribution's own kernel does by default. When the question is about settings the collection already sets, or which settings weaken or cancel each other, each position groups the settings that share a mechanism and says, with a load-bearing, sourced claim, which one takes precedence. Every position has at least one load-bearing claim. No model sees another's work. |
| 2b. Predictions and estimates | Only when the frame defers its predictions, because the candidates are not known until the models have researched | The first model writes `predictions.json` from the positions, with web access, and you accept or edit it. Each model then estimates alone, with web access: `pN/estimate.json` with its probabilities, base rates, and any new claims behind them. |
| 3. Check | Script; each command runs in a sandbox without asking, or asks you if bubblewrap is not usable | `pN/checks.json` and the saved sources. |
| 4. Disprove | Each model, once, no web access | `pN/disproof.json`: a verdict on every load-bearing claim of the other positions: `stands`; `disproved`, as "because, instead, the risk is" with evidence that the claim is false; or `unsupported`, when the cited source does not establish it, with the check that would settle it. An unsupported claim stays open and is never removed. Positions are labelled `P1`, `P2`, not by model. |
| 5. Reply | Each model, once, with web access and no shell | `pN/final.json`: `concede`, `defend` with evidence, or `correct` with the claim's new text (the claim keeps its weight) for each disproof of its own claims, if any, the corrected count when a corrected claim is one of its base rates, an `adopt` or `not_adopted` answer for each base rate another model found where it found none, an `explained` or `blocked` answer for each of its base-rate claims whose command failed, then, after reading every position and disproof, the final position and probabilities, what changed its mind, and what it still disputes. |
| 6. Summary | The second model, no web access | `summary.md`, written from the final positions, their claims, the check results, the disproofs, and the check result of each saved source a disproof or defence quotes. It opens with the most decision-relevant statement and backs each conclusion with a claim, not a head count. The script keeps only the text between `<summary>` tags, so a remark about the work around it never reaches the result. The model that wrote the frame does not write the summary. |
| 7. Result | Script | `RESULT.md`: a first-line warning when most load-bearing claims are guesses, the summary, the groups of settings checked for precedence, each setting's coverage by each benchmark, with a dispute or a partly checked setting marked and settings the collection already sets listed apart (and kept in the table when a model proposes another value), each prediction's base rates as counts, a corrected count in place of the first, and a count whose command failed shown as blocked until it is explained, and its probabilities before and after (both numbers for two models, otherwise median and range), a prediction about what an edition newly requires with the baseline it was checked against, a report whose claim was withdrawn counted as unknown and never cited, a prediction a model reports as settled shown as settled with no median, unless that model conceded the cited claim, every disproof and its reply (because, instead, risk, and the evidence) with what the evidence check says about the evidence each side cites, each model's probabilities, each model's unresolved disagreement in its own words, and the evidence check. |

| Option | Meaning |
|--------|---------|
| `--with INTERFACE:MODEL` | A panel member: `claude:MODEL` or `copilot:MODEL`. Give 2 to 4 different models; `MODEL_A` and `MODEL_B` in the example must differ. Three from different families are recommended, and the script warns otherwise. |
| `--output forecast\|suggestion\|both` | What the result holds. Default `both`. `suggestion` has no predictions. |
| `--context DIR` | A directory the question is about. Every model can read it. |
| `--exclude-url URL` | An address the panel must not use, with everything under it on the same host (`example.com/a` covers `example.com/a/b`, not `example.com/ab` or `example.com.au`). With a query, it covers that page whenever the same parameters are given, in any order; `utm_*` and click identifiers are ignored. A wildcard or an IPv6 address is refused. Repeat for more. Every model is told; Copilot is also given `--deny-url`; a reply that cites one is refused. Claude Code has no per-address block, so a Claude model can still read it without citing it. |

The directory is `advice/` plus the question in lower case with hyphens, for example
`advice/what-is-the-future-of-linux-security/`. Repeat the same command to resume a stopped run.
A run is one framing session, one research, one disprove, and one reply session per model, and one
summary: 11 sessions for a panel of three, or 15 when the frame defers the predictions. A reply that cannot be read as the expected JSON gets one request for a corrected reply,
without web access, before the run stops.

Use `ask` when the question is open and no one answer can be checked yet. The checks still apply to
what the positions rest on; the predictions themselves are settled only when their dates pass.

## Run

```bash
./advise.py new ssh-kex
"${EDITOR}" advice/ssh-kex/CRITERIA.md
./advise.py run ssh-kex --context ../ansible-role-hardening --second-reviewer copilot:MODEL
./advise.py decide ssh-kex applied --url https://github.com/OWNER/REPO/commit/SHA --recheck 2027-06-01
```

| Step | Done by | Output |
|------|---------|--------|
| 1. Criteria | You | `CRITERIA.md`: the question, the decision, the constraints, and the pass criteria. |
| 2. Draft | Author, web access, no shell | `draft.md` and `claims.json`. |
| 3. Check | Script; each command runs in a sandbox without asking, or asks you if bubblewrap is not usable | `checks.json` and the saved sources. |
| 4. Review | Two reviewers, no shell, no web access | `review-a.json` and `review-b.json`, at most five findings each. |
| 5. Revise | Author | Corrected draft, and `response.json` with one answer per finding. |
| 6. Check | Script | The same check on the corrected claims. |
| 7. Rebuttal | A reviewer whose finding was refuted | One reply: withdraw, or uphold with evidence. |
| 8. Advice | Script | `ADVICE.md`. No model writes the evidence table or the dissent. |
| 9. Decision | You | One row in `advice/DECISIONS.tsv`. |

A run is four model sessions, and up to six when findings are contested. `run` needs criteria that a
reader can judge true or false; a question with no decision behind it belongs to `ask`.

## Why This Shape

Each part below answers a defect in the earlier format, kept in `meta/`, or a published result. Most
of the studies cover code review or question answering. Two measure forecasts made by several
models; none measures open-ended suggestions.

| Choice | Reason |
|--------|--------|
| Research alone before seeing any other position | After misleading early signals, agents that shared a message board believed the wrong answer more often than agents working alone: 69 against 32 per cent for Sonnet 5.5 ([Anthropic, 2026-12-09](https://www.anthropic.com/research/multi-agent-governance)). `ask` collects each position and its probabilities before anyone sees another, and reports both sets, so the effect of the disprove pass is visible rather than assumed. |
| One disprove pass, evidence only, no discussion | Agreement between models is not evidence, so the models do not converse: each tries to disprove every load-bearing claim of the others, and the script reports what the evidence check says about each disproof. More debate rounds raise agreement without reliably raising accuracy ([arXiv:2612.20577](https://arxiv.org/abs/2612.20577), 2026-12-13). Free-form critique scored below a single reviewer, and critique that had to cite evidence scored above it ([arXiv:2608.18167](https://arxiv.org/abs/2608.18167)). |
| Different models, separate research, one exchange | On 202 resolved binary questions, groups of three different models (GPT-5, Claude Sonnet 4.5, Gemini Pro 2.5) that saw each other's forecasts and reasoning before updating lowered mean log loss from 0.501 to 0.481 when all held the same information (p = 0.017); with distributed information the gain was similar (0.475 to 0.453) but not significant (p = 0.18), and groups of three instances of one model gained nothing ([Schneider and Schramm, arXiv:2512.22625](https://arxiv.org/abs/2512.22625), Table 1). On 250 binary questions from prediction markets, agents with partly private evidence that exchanged arguments but not numbers scored a Brier of 0.1647, against 0.1815 when every agent held all the evidence, and agents given identical evidence herded ([Li et al., arXiv:2607.01661](https://arxiv.org/abs/2607.01661) v2, Tables 1 and 2). Both score yes-or-no forecasts only. |
| Models from different families | One same-model review and one cross-model review matched 56.7 per cent of planted errors, against 42.7 per cent for two same-model reviews ([Song, arXiv:2610.01471](https://arxiv.org/abs/2610.01471), single author, not peer reviewed). |
| Claims read against the full source | Across 14 models most links worked, but frontier models' cited facts matched the source in 39 to 77 per cent of cases ([arXiv:2605.06635](https://arxiv.org/abs/2605.06635)). A quote check alone finds the rarer failure. |
| Commands before opinions | Given the results of official tests, five of six reviewers improved on both missed defects and false alarms. Generated tests helped less ([arXiv:2610.01023](https://arxiv.org/abs/2610.01023)). |
| A lookup limit | Raising the limit from 2 to 150 tool calls lowered one model's factual accuracy from 80.0 to 57.9 per cent ([arXiv:2605.06635](https://arxiv.org/abs/2605.06635)). |
| A frame you accept first | Agreeing how success is checked before work starts is part of Anthropic's harness design ([2026-03-24](https://www.anthropic.com/engineering/harness-design-long-running-apps)). For a forecast, that means predictions with a date and a resolution source. |

## Repository Contents

| Path | Role |
|------|------|
| `advise.py` | Runs both flows and records decisions. Python 3.11 or later, standard library only. |
| `check_claims.py` | Fetches sources, finds quotes, and runs commands in a sandbox or after approval. |
| `roles/` | What the panel, the author, and the reviewers are told. |
| `templates/` | The criteria, the claims file, and the advisory structure. |
| `instructions/written_language_instructions.md` | Writing standards for every model. |
| `ORCHESTRATION.md` | Options, permissions, files, cost, and limits. |
| `advice/` | Created on first use. One directory per question or topic. |
| `meta/` | Runs of the earlier format, about this repository. |

## Scope

What it does not do:

- It does not prove that a source supports a claim. `quote-found` means the words are there. Judging
  support is the models' task, and they miss things.
- It does not score forecasts yet. Each prediction has a date and a resolution source so that it can
  be scored later; until then the probabilities are unchecked.
- It does not make models independent of each other's training. Three models can share a mistake.
  The before-and-after figures show agreement, not accuracy.
- It does not know whether the advice was good. `advise.py report` counts what was applied and how
  many findings led to a change. If decisions accumulate and none changes what you ship, stop using
  it.
