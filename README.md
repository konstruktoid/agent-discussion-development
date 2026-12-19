# Agent Discussion Development

Ask a question. Get advice whose evidence was checked before it reached you.

## What This Is

You state a question and what a good answer must satisfy. One session drafts advice and lists every
claim the advice rests on. A script fetches each source, looks for the quoted words, and runs the
commands you approve. Two reviewers then read the result separately, and neither sees the other's
review. The author answers each finding, and a reviewer may reply once to a refusal.

You read one file: the recommendation, the evidence table, and both sides of any dispute that
survived.

```bash
./advise.py new ssh-kex
"${EDITOR}" advice/ssh-kex/CRITERIA.md
./advise.py run ssh-kex --context ../ansible-role-hardening --second-reviewer copilot:MODEL
./advise.py decide ssh-kex applied --url https://github.com/OWNER/REPO/commit/SHA --recheck 2027-06-01
```

## The Flow

| Step | Done by | Output |
|------|---------|--------|
| 1. Criteria | You | `CRITERIA.md`: the question, the constraints, and the pass criteria. |
| 2. Draft | Author, web access, no shell | `draft.md` and `claims.json`. |
| 3. Check | Script, and you approve each command | `checks.json` and the saved sources. |
| 4. Review | Two reviewers, no shell, no web access | `review-a.json` and `review-b.json`, at most five findings each. |
| 5. Revise | Author | Corrected draft, and `response.json` with one answer per finding. |
| 6. Check | Script | The same check on the corrected claims. |
| 7. Rebuttal | A reviewer whose finding was refuted | One reply: withdraw, or uphold with evidence. |
| 8. Advice | Script | `ADVICE.md`. No model writes the evidence table or the dissent. |
| 9. Decision | You | One row in `advice/DECISIONS.tsv`. |

A run is four model sessions, and up to six when findings are contested.

## Why This Shape

This replaces a format in which an analyst and a challenger argued for three rounds in one file. The
runs are kept in `meta/`. Each part below answers a defect in that format or a published result. Most
of the studies cover code review or question answering. None measures advice of this kind.

| Choice | Reason |
|--------|--------|
| Blind reviewers | After misleading early signals, agents that shared a message board believed the wrong answer more often than agents working alone: 69 against 32 per cent for Sonnet 5.5 ([Anthropic, 2026-12-09](https://www.anthropic.com/research/multi-agent-governance)). The shared discussion file worked like that board. |
| A second model family | One same-model review and one cross-model review matched 56.7 per cent of planted errors, against 42.7 per cent for two same-model reviews ([Song, arXiv:2610.01471](https://arxiv.org/abs/2610.01471), single author, not peer reviewed). |
| Claims read against the full source | Across 14 models most links worked, but frontier models' cited facts matched the source in 39 to 77 per cent of cases ([arXiv:2605.06635](https://arxiv.org/abs/2605.06635)). A quote check alone finds the rarer failure. |
| Commands before opinions | Given the results of official tests, five of six reviewers improved on both missed defects and false alarms. Generated tests helped less ([arXiv:2610.01023](https://arxiv.org/abs/2610.01023)). |
| A lookup limit | Raising the limit from 2 to 150 tool calls lowered one model's factual accuracy from 80.0 to 57.9 per cent ([arXiv:2605.06635](https://arxiv.org/abs/2605.06635)). |
| One rebuttal, evidence only | More debate rounds raise agreement without reliably raising accuracy ([arXiv:2612.20577](https://arxiv.org/abs/2612.20577), 2026-12-13). Free-form critique scored below a single reviewer, and critique that had to cite evidence scored above it ([arXiv:2608.18167](https://arxiv.org/abs/2608.18167)). |
| Criteria written first, by you | Agreeing how success is checked before work starts is part of Anthropic's harness design ([2026-03-24](https://www.anthropic.com/engineering/harness-design-long-running-apps)). |

## Repository Contents

| Path | Role |
|------|------|
| `advise.py` | Runs the flow and records decisions. Python 3.11 or later, standard library only. |
| `check_claims.py` | Fetches sources, finds quotes, and runs approved commands. |
| `roles/` | What the author and the reviewers are told. |
| `templates/` | The criteria, the claims file, and the advisory structure. |
| `instructions/written_language_instructions.md` | Writing standards for the author. |
| `ORCHESTRATION.md` | Options, permissions, files, cost, and limits. |
| `advice/` | Created on first use. One directory per topic. |
| `meta/` | Runs of the earlier format, about this repository. |

## Scope

Use it where the answer is contestable, being wrong costs something, and at least some of the
evidence can be checked. One search settles a lookup for less.

What it does not do:

- It does not prove that a source supports a claim. `quote-found` means the words are there. Judging
  support is the reviewers' task, and they miss things.
- It does not help much when no claim can be checked. The advice then rests on model judgement, and
  its pass criteria read "unchecked".
- It does not know whether the advice was good. `advise.py report` counts what was applied and how
  many findings led to a change. If decisions accumulate and none changes what you ship, stop using
  it and keep `templates/ADVICE.md`.
