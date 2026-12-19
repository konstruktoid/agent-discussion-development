# Arm Comparison: Orchestrated Against Solo

> Corrected on 2026-12-19. The second finding under "What the Pair Does Establish" and the evidence
> under "The Finding That Changes the Design" do not stand. See "Corrections" in `meta/README.md`.

One matched pair, same subject, run 2026-08-07 and 2026-08-08. This is the screen that
`meta/repository-direction-ADVICE.md` made action 4 and that `meta/repository-direction-SOLO-ADVICE.md`
made action 1. It is n equal to one and settles nothing on its own. It is recorded because a matched
pair that is not written down stops being evidence.

## The Two Arms

| | Orchestrated | Solo |
|---|---|---|
| Advisory | `meta/repository-direction-ADVICE.md` | `meta/repository-direction-SOLO-ADVICE.md` |
| Shape | Analyst and challenger, 3 rounds, then advisory and dissent | One session: research, draft, self-attack, revise, write |
| Invocations | 8 sessions | 1 session, 105 internal turns |
| Analyst or author | Claude Opus 5 | Claude Opus 5 |
| Second participant | Copilot, `gpt-5.3-codex` | None |
| Cost | 5.783600 USD and 64.1012 AIU | 8.030794 USD |
| Wall clock | 1,451 s | 1,117 s |
| Output tokens | 83,704 plus 15,825 | 85,302 |
| Prose words, excluding Sources | 1,841 | 1,236 |
| Permission denials | 8 across the analyst's turns | 0 |

## The Confound

The arms differ in more than the thing under test, and the difference favours the solo arm.

The orchestrated run executed before commit `ae01f11`. Its analyst ran under
`--permission-mode acceptEdits` with no tool grant, so `WebSearch`, `WebFetch`, and `Bash` were
refused on every one of its four turns. Every external claim in the orchestrated advisory came from
the challenger. The solo run executed after the fix, with all three tools and zero denials.

The comparison therefore measures a crippled analyst plus a tooled challenger against a tooled solo
session. It does not measure orchestration. Both advisories identified this confound independently:
the orchestrated one at its closing access disclosure, the solo one at its action 1 and its first
self-attack entry.

A clean pair requires rerunning the orchestrated arm under the current commit. Until that exists,
nothing below should be read as the harness losing.

## What the Pair Does Establish

Three findings survive the confound, because none of them depends on which arm won.

**A solo session with the template produces a first-class advisory.** The solo arm hit every
structural requirement: an action table with first steps, effort and preconditions; tripwires on
every speculative claim; a populated corrections section. It also honoured the 1,200-word prose cap
that the orchestrated arm exceeded by 53 per cent, though that cap did not exist when the
orchestrated arm ran.

**A single session can catch its own fabrication.** The solo arm's phase 3 withdrew a statistic it
had produced in phase 2, recording that the figure "is absent from arXiv:2505.17656 and appears only
in a search summary of it". That is the failure mode the challenger exists to catch, caught without a
challenger. Its other three corrections are of the same kind: claims narrowed or dropped against
cited repository evidence.

**Both arms independently retrieved literature against the repository's premise.** The orchestrated
arm found Zhang et al., Tran and Kiela, and Smit et al.; the solo arm found Tran and Kiela,
Jwalapuram et al., Bertalanič and Fortuna, and the Anthropic multi-agent post. All five arXiv
identifiers cited by the solo arm return HTTP 200. The two arms agree: multi-agent debate does not
beat a single agent at matched budget on checkable tasks.

## The Finding That Changes the Design

The solo arm surfaced one controlled result neither the orchestrated arm nor the repository's own
design had: Song, arXiv:2603.12123, 12 March 2026, reporting that a review performed in a fresh
session detects injected errors better than one performed in the producing session, 28.6 per cent
against 24.6 per cent F1 over 360 reviews, p equal to 0.008, d equal to 0.52, with a second
same-session review adding nothing.

If that holds, the mechanism this repository benefits from is **context separation**, not adversarial
debate and not model diversity. Context separation costs two sessions. The current format spends
eight. The solo arm's own caveats apply and are stated in its self-attack section: single author,
unreviewed, measuring injected-error detection rather than advice quality, and both arms in that
study miss over 70 per cent of errors.

## Consequence for Expansion

Adding participants is the expansion this evidence argues against. Three participants is twelve or
more invocations of a format whose second participant is not yet shown to earn its place, against a
literature that reports no multi-agent advantage at matched budget and one study reporting that a
second same-session review adds nothing.

The expansion the evidence supports is the opposite: fewer invocations, with the reviewer in a
separate context. Whether that reviewer should be a different model family is untested. Neither
arm's literature separates cross-family from same-family review, and the solo arm carried it as an
open question.

## What Would Settle It

1. Rerun the orchestrated arm on this subject under the current commit, so the pair is matched on
   tool access. Until then the confound stands.
2. Run a third arm: produce in one session, review in a fresh session against the same template,
   revise. Two or three invocations. This is the Song configuration, and it is the cheapest arm of
   the three.
3. Judge the three advisories blind, labels stripped and order randomised, against a rubric fixed
   before the runs.
