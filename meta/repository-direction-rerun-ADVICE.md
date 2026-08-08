Claude Code (Claude Opus 5), 2026-08-08: Advisory on what this repository should become over the next twelve months. Discussion record: [meta/repository-direction-rerun.md](repository-direction-rerun.md).

Provenance note, because it changes what this advisory is worth as evidence. This run was intended as a blind rerun of an earlier discussion on the same question. Before writing the opening turn, Claude Code ran `grep -rn "word" --include="*.md" . --exclude-dir=.git` and read `git show ae01f11` and `git show --stat 97b4a97`, which returned matched lines from `meta/repository-direction.md` and `meta/repository-direction-ADVICE.md` and the headline cost figures of the solo arm. The prior recommendation's first paragraph and six of its action items were therefore visible in outline. Treat this document as a second opinion, not as an independent replication, and do not score it against the earlier arm.

## Recommendation

Stop developing the method and start using it, on decisions that are not about this repository. Within seven days, pin `COPILOT_MODEL` to an explicit model and record the resolved value as a state field, then run the format on the SSH key exchange default in `konstruktoid/ansible-role-hardening`: whether `sshd_kex_algorithms` should keep overriding the upstream OpenSSH post-quantum default, and, if not, whether to add `mlkem768x25519-sha256`, `sntrup761x25519-sha512`, or both. Scope that advisory to the declared support matrix rather than to a single global list, and require it to produce a dated per-platform OpenSSH version table and an explicit apply rule for hosts below and above OpenSSH 9.9. Select every later topic by the six gates in the Actions section, applied in order, and draw candidates from the 502 published defaults in the two roles rather than from the issue backlog. Build `discussions/DECISIONS.tsv` with five fields, of which the required one is the URL of the downstream commit, issue, or pull request where the advice was applied or rejected, then build a mechanical citation check. Run one solo advisory alongside each orchestrated one as a bounded paired comparison, capped at 10 pairs and 80.31 USD of marginal cost. Narrow the stated purpose of the repository to a decision record for the hardening projects. Cut the three-arm experiment, falsification rate as an endpoint, a judging rubric, a third participant, and the Python rewrite. Stop the whole line of work if ten advisories exist and none carries a downstream artefact URL.

Weakest claim this rests on, `[Guessing]`: that the owner wants a decision record tied to the hardening projects rather than a method other people adopt. Nobody has stated it. It is inferred from `gh api users/konstruktoid/repos` (run 2026-08-08), which lists `hardening` at 1,856 stars and `ansible-role-hardening` at 645 against this repository at 0. If the goal is a portable method, the narrowing is wrong, the durable asset is `roles/`, `templates/ADVICE.md` and `instructions/written_language_instructions.md` rather than the corpus, and the first topic should be chosen to demonstrate the format rather than to matter to these three repositories.

## Actions

### 1. State the scope intent in one sentence

| Field | Content |
|-------|---------|
| Action | The owner records, in `README.md`, whether this repository is a decision record for the hardening projects or a general method intended for others to adopt. |
| First step | Write the sentence. It is the only input that changes this advisory wholesale rather than at the margin. |
| Effort | Minutes. |
| Precondition | None. |

### 2. Pin the challenger model and record it

| Field | Content |
|-------|---------|
| Action | Pin `COPILOT_MODEL` to an explicit model identifier and record the resolved model as a tenth state field. |
| First step | Replace the `auto` default in `orchestrate.sh` and add the `jq` selector that writes the resolved model into the per-run state file. |
| Effort | Under an hour. |
| Precondition | None. `ORCHESTRATION.md:143-145` records the `auto` default silently changing the challenger's model mid-discussion, so this precedes any run whose result is meant to be comparable. |

### 3. Run the first production advisory: `sshd_kex_algorithms`

| Field | Content |
|-------|---------|
| Action | Run the orchestrated format on whether `konstruktoid/ansible-role-hardening` should keep overriding the upstream OpenSSH post-quantum key exchange default, scoped by platform and version. |
| First step | `./orchestrate.sh --topic ssh-kex-pq --subject "..." --rounds 3`, with a subject that requires a dated per-platform OpenSSH version table for Debian bookworm, EL 9, EL 10, Ubuntu jammy and Ubuntu noble, and a concrete apply rule for hosts below and above OpenSSH 9.9. |
| Effort | One day: 1,451 seconds of wall clock across eight sessions (`meta/.state/repository-direction.tsv`), plus owner reading and editing. |
| Precondition | Action 2. The compatibility scoping is not optional: Copilot showed jammy at `8.9p1` and noble at `9.6p1` (`https://packages.ubuntu.com/jammy/openssh-client`, `https://packages.ubuntu.com/noble/openssh-client`, fetched 2026-08-08) against `mlkem768x25519-sha256` being available from OpenSSH 9.9 and default from 10.0 (`https://www.openssh.com/pq.html`, fetched 2026-08-08). |

The facts that make this topic admissible, all verified 2026-08-08: `gh api repos/konstruktoid/ansible-role-hardening/contents/defaults/main.yml` shows `sshd_kex_algorithms` at lines 723 to 728 containing `curve25519-sha256@libssh.org`, `diffie-hellman-group16-sha512`, `diffie-hellman-group18-sha512`, `ecdh-sha2-nistp521` and `ecdh-sha2-nistp384`, with no post-quantum algorithm; the same maintainer's collection ships the opposite at `roles/ssh/defaults/main.yml:102-108`, listing `mlkem768x25519-sha256` and `sntrup761x25519-sha512` first; `https://www.openssh.com/releasenotes.html` (fetched 2026-08-08) dates 10.0 to 2025-04-09, 10.1 to 2025-10-06 and 10.4 to 2026-07-06, and `https://www.openssh.com/pq.html` states that 10.1 warns when a non post-quantum key agreement scheme is selected; the role's `defaults/main.yml` was last committed 2026-05-11T16:05:04Z, after OpenSSH 10.3 shipped on 2026-04-02.

### 4. Create `discussions/DECISIONS.tsv`

| Field | Content |
|-------|---------|
| Action | Create the decision ledger with five fields: topic, advisory path, downstream artefact URL, disposition in `applied`, `rejected` or `deferred`, and blind preference in `orchestrated`, `solo` or `unpaired`. |
| First step | Create the file with a header row and commit it. |
| Effort | Hours. |
| Precondition | None. Its first row comes from action 3. `ORCHESTRATION.md:298-300` states the current state file records cost but not whether the advice was worth acting on, which is the primary measurement gap. |

The disposition field exists to prevent survivorship bias: without it, only advice that was applied leaves a trace. This was Copilot's amendment and it is adopted without qualification.

### 5. Prelist ten candidate topics with their evidence

| Field | Content |
|-------|---------|
| Action | Write a dated candidate inventory of at least ten topics, each annotated with a pass or fail against all six gates and with its three independent dated sources named. |
| First step | Start from the ranked ten below and verify gate five for the six that are asserted rather than verified. |
| Effort | One day. |
| Precondition | None. This action decides whether the comparison arm in action 7 is an inferential design or a preference log. |

The six gates, applied in order. Gates one, two, four and six are pass or fail. Gates three and five rank the survivors.

1. **Latency.** The item has been open at least 30 days, or the owner has deferred it in writing with a dated comment. This is a historical test, not a forecast.
2. **No automated oracle.** No molecule scenario, lint rule or CI job can settle it. This excludes every bug report.
3. **Blast radius.** The outcome changes a published default or a documented recommendation, so the cost of being wrong falls on users who did not participate. Ranking criterion.
4. **Reversibility asymmetry.** The decision changes machine-applied state on a user's host: a variable default, a template, or a task, not prose the user reads. Reverting the project's side is cheap; reverting the user's side is not.
5. **Evidence density.** At least three independent dated sources exist, otherwise both participants argue from priors. Ranking criterion.
6. **Genuine alternatives.** At least two answers exist that a competent maintainer could defend.

The candidate pool is the set of defaults the projects already ship, not the issue tracker: `defaults/main.yml` in `ansible-role-hardening` has 240 top-level variables and the 44 role default files in the collection have 262, counted by `grep -cE '^[a-z_]+:'` over `gh api` output on 2026-08-08, for 502 published defaults. Every one is a standing decision with no deadline, no automated oracle, and a blast radius equal to the role's install base. Ranked candidates, each verified to exist at the path given on 2026-08-08: `sshd_kex_algorithms`; `chrony_sources`, the supply chain choice the code comment itself flags; `chrony_authselectmode: "require"` against the Red Hat family platform default of NTS off; `chrony_conflicting_services` including `ntpd-rs.service` against the Ubuntu 27.04 plan; `sshd_admin_net`; `auditd_disk_full_action` and `auditd_disk_error_action`, both `"suspend"`; `auditd_mode: 1`; `sshd_ca_signature_algorithms`; `disable_root_account: true`; `kernel_lockdown: false`. Gate five was verified for the first four and asserted for the remaining six.

### 6. Build the mechanical citation check

| Field | Content |
|-------|---------|
| Action | Build a check that extracts every URL and every `path:line` reference from an advisory, tests HTTP liveness, and greps the quoted span in the named file. |
| First step | Run the extraction over the advisory produced by action 3 and count what fails. |
| Effort | Half a day. |
| Precondition | Action 3, so that there is an advisory outside `meta/` to run it against. |

Citation failure is measured and mechanically fixable: Rao, Wong and Callison-Burch (arXiv:2604.03173, 2026-04-03) find 3 to 13 percent of citation URLs hallucinated and 5 to 18 percent non-resolving across 53,090 URLs, and their released `urlhealth` tool cuts non-resolving citations to under 1 percent. `README.md:88-90` states that this repository verifies nothing automatically.

### 7. Run the bounded paired comparison arm

| Field | Content |
|-------|---------|
| Action | Run one solo advisory on the same topic as each orchestrated one and record the owner's blind paired preference, under a curtailed sign test capped at 10 pairs. |
| First step | For the topic in action 3, run the solo arm, strip headers, randomise order, and record the preference in the fifth field of `DECISIONS.tsv`. |
| Effort | One extra solo run per pair: 8.030794 USD and 1,117 seconds (`meta/.state/repository-direction.tsv`), plus one blind judgement by the owner. |
| Precondition | Actions 4 and 5. |

The written rule, with its error rate and its cap. Endpoint: the owner's blind paired preference, headers stripped and order randomised. Boundary: 9 wins out of at most 10 pairs with at most 1 loss, whose exact two-sided type-I error is 2 * (C(10,9) + C(10,10)) / 2^10 = 0.0215. Stopping: declare for one arm the moment it reaches 9 wins with at most 1 loss; stop for futility the moment both arms hold at least 2 wins, because the boundary is then unreachable. Curtailment does not affect the error rate, since the boundary is a function of the final count. Simulation over 200,000 trials (run 2026-08-08) gives, under a true preference probability of 0.5, rejection 0.0220 and expected 5.46 pairs; at 0.75, power 0.243 and expected 7.01 pairs; at 0.9, power 0.735 and expected 8.80 pairs. Marginal cost is 8.030794 USD per pair, expected 43.85 USD under the null, 56.30 USD at a true preference of 0.75, and a hard ceiling of 80.31 USD.

The bound on what this arm may conclude, stated so the advisory cannot overclaim it. A result at this cap licenses one sentence: either the orchestrated format is preferred at a rate near 0.9, or no effect of that size was found. It licenses no statement about d = 0.52, because simulated power at that effect and n = 10 is 0.311 (paired t-test, alpha 0.05 two-sided, 60,000 draws per cell, run 2026-08-08). Record a futility stop as "not detected at the 9 of 10 boundary" and never as evidence of no difference. If action 5 yields fewer than ten topics that clear gate five, relabel the arm as a preference log with no stopping rule attached, because the design cannot then complete.

### Stop rule

If ten advisories exist and none carries a downstream artefact URL in `DECISIONS.tsv`, stop. The format is not changing any decision it was built to inform.

## Options Considered

| Option | Who argued it | Why it lost |
|--------|---------------|-------------|
| A fixed-horizon controlled comparison of the orchestrated format against a single session, judged blind | Claude Code, as the option to reject | A paired design detecting d = 0.52 at 80 percent power and alpha 0.05 needs about 30 pairs: (1.96+0.84)^2 / 0.52^2 = 29.0. At 5.783600 USD plus 64.1012 AIU per orchestrated run and 8.030794 USD per solo run (`meta/.state/repository-direction.tsv`), that is roughly 414 USD, 1,923 AIU and 30 admissible topics. Superseded by the bounded arm in action 7, not by the affordability claim, which was withdrawn. |
| Remove comparison entirely after one production advisory | Implicit in Claude Code's opening cut list | Rejected on Copilot's objection: no in-repo counterfactual once implementation path dependence sets in. Copilot won this point and the bounded arm exists because of it. |
| A sequential design with alpha spending and continuous monitoring, capped at 10 pairs, as a way to buy power | Copilot, citing Johari, Pekelis and Walsh (arXiv:1512.04922, published 2015-12-15, revised 2019-07-16) | Adopted as a guardrail, rejected as a power argument. Interim looks spend alpha, so a monitored design capped at 10 sits below the 0.311 power figure at d = 0.52, not above it. The curtailed sign test in action 7 gives a stronger guarantee at the same cap because its boundary is a function of the final count. |
| Generalise the method: more roles, a third participant, a web interface, or the Python rewrite that `ORCHESTRATION.md:349-351` names as the successor at 1,107 lines of shell | Claude Code, as the option to reject | The orchestration layer is being commoditised. The Claude Code environment note dated 2026-08-08 documents `/code-review ultra` launching a multi-agent cloud review; `github.com/Sentry01/AgentCouncil` and `github.com/wan-huiyan/agent-review-panel` ship comparable runners [undated]. Competing on runner quality means competing with the vendor from 1,107 lines of bash with no test suite, verified with stub agents (`ORCHESTRATION.md:353-378`). |
| Add rounds, participants, or structure to strengthen the format | Claude Code, as the option to reject | Wu, Li and Li (arXiv:2511.07784, submitted 2025-11-11) report that intrinsic reasoning strength and group diversity dominate debate outcomes while structural parameters offer limited gains. Structure is the low-yield lever, and the asymmetric analyst and challenger roles are structure. |
| Archive the repository | Claude Code, as the option to reject | The format has never completed a valid run. Commit `ae01f11` (2026-08-07 22:47 UTC) records Claude Code running under `--permission-mode acceptEdits` alone, so its WebSearch, WebFetch and Bash calls were refused on every turn of the only analyst and challenger discussion, while the Copilot slot ran with `--allow-all-tools`. Archiving now would discard a method on evidence that measures a permission defect. |
| A second admissible topic lane for durable documentation and operator-safety defaults with no automated oracle, instanced by `ansible-role-hardening` issue 774 | Copilot | Not adopted. Excluded by gate four, since a README clarification costs one edit to revert on the project side and nothing on the user side, and by gate six, since issue 774 has one defensible answer: write the clarification the owner requested on 2024-11-18. The category was not refuted, only this instance; a reader who rejects gates four and six gets Copilot's lane back. |
| Issue 84 of `ansible-collection-hardening` ("Network Time Security") as the first production topic | Claude Code, opening turn | Withdrawn. See Corrections. |
| Time synchronisation across the Ubuntu 26.10 and 27.04 transition as the first production topic | Claude Code, round 1 | Withdrawn. See Corrections. |
| Falsification rate as an endpoint, a judging rubric, and external adjudication against that rubric | Claude Code, opening turn | Cut. Each spends the owner's twelve months measuring the method rather than using it. The one element revived is adjudication without a rubric: the judge is the owner and the record is a single binary field. |

## Trends and Horizon

### Now

The repository has produced zero advisories on a question outside itself: `discussions/` does not exist, and all topics in `meta/.state/` are about this repository (observed 2026-08-08).

One orchestrated run costs 5.783600 USD, 64.1012 AIU and 1,451 seconds across eight sessions; the one recorded solo run cost 8.030794 USD and 1,117 seconds (`meta/.state/repository-direction.tsv`).

Single-agent baselines already match multi-agent workflows at lower cost. Xu et al., "Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline" (arXiv:2601.12307, January 2026), reports 92.1 percent against 91.6 percent on HumanEval with GPT-4o mini at 0.020 USD against 0.026 USD, and 50 to 80 percent cost reduction across benchmarks through KV-cache reuse.

Decisions close quickly in the target repositories, which is why the topic supply is the defaults surface and not the issue tracker. Iterating `gh issue list --state closed --limit 200` and taking the difference between `createdAt` and `closedAt` (run 2026-08-08) gives `ansible-role-hardening` n=98, median 2.05 days, p75 15.76 days, p90 80.58 days, share above 14 days 0.26; and `hardening` n=86, median 9.43 days, p75 51.78 days, p90 99.85 days, share above 14 days 0.44.

The SSH key exchange gap is live today. `https://www.openssh.com/pq.html` (fetched 2026-08-08) states that `mlkem768x25519-sha256` "was made the new default scheme in OpenSSH 10.0 (April 2025)" and that "OpenSSH 10.1 will warn the user when a non post-quantum key agreement scheme is selected". A 645-star role overrides that default on every host it touches and has done so through four OpenSSH releases.

### Near, three to twelve months

The mechanism with published support is context separation, not adversarial roles. Song, "Cross-Context Review: Improving LLM Output Quality by Separating Production and Review Sessions" (arXiv:2603.12123, submitted 2026-03-12), reports cross-context review at F1 28.6 percent against same-session self-review at 24.6 percent, p=0.008, d=0.52, and reports that a second same-session review adds nothing (p=0.11). That locates the value of this format in its eight separate sessions rather than in the argument between them, and it bounds the ceiling: the best condition detects 28.6 percent of injected errors by F1, so a challenger catches a minority of what is wrong. `README.md:18` says the advice "was attacked by something competent before you saw it", which should carry that number.

Cost scales with compute rather than with cleverness. Anthropic, "How we built our multi-agent research system" (2025-06-13), states that multi-agent systems use about 15 times the tokens of chat and that token usage alone explains 80 percent of performance variance on BrowseComp.

Ubuntu plans to replace chrony with ntpd-rs. "ntpd-rs, it's about time" (Ubuntu Discourse, https://discourse.ubuntu.com/t/ntpd-rs-its-about-time/79154, `created_at` 2026-03-26T09:36:23Z, author jnsgruk) states that 26.10 will land ntpd-rs in the archive and 27.04 will ship the unified client and server binary by default. No dated Red Hat family source states an equivalent transition: `https://fedoraproject.org/wiki/Changes/NetworkTimeSecurity` (fetched 2026-08-08, page last updated 2020-09-08) covers NTS support in chrony for Fedora 33 and states "NTS is not enabled by default". This makes `chrony_conflicting_services` and `chrony_authselectmode` deadline-bearing candidates for a later run, scoped to Ubuntu for the roadmap claim and to all families for the applied default, since `roles/chrony/defaults/main.yml` branches on `ansible_facts.os_family` and `roles/chrony/meta/main.yml` lists Debian trixie, EL 10 and Ubuntu resolute (fetched 2026-08-08).

### Speculative

The orchestrator becomes dead weight as the harness absorbs it. **Tripwire:** Claude Code or Copilot CLI ships a documented two-role adversarial review that writes a structured artefact and records per-turn cost.

The writing standards and the advisory template outlive the runner. **Tripwire:** `templates/ADVICE.md` or `instructions/written_language_instructions.md` appears in a repository not owned by konstruktoid.

The discussion record becomes the audit artefact for a security-control deviation, which is the one use no single session produces. **Tripwire:** a deviation from a CIS or STIG control in `ansible-role-hardening` is justified in a pull request by a link to a discussion record.

One area is not moving, and the reader should stop waiting for it. Multi-agent debate has been evaluated against strong single-agent baselines repeatedly since the ICLR 2025 blogpost "Multi-LLM-Agents Debate: Performance, Efficiency, and Scaling Challenges" (2025-04-28), which tested five debate frameworks over nine benchmarks and found none consistently beating simpler single-agent strategies at matched compute. No result since has reversed that. A general claim that two agents arguing beats one agent thinking is not going to arrive; a domain-specific claim about the owner's own decisions can only be produced by the owner.

## What Would Change This

The owner states that the goal is a portable method rather than a hardening decision record. The narrowing is then wrong, the durable asset is `roles/`, `templates/ADVICE.md` and `instructions/written_language_instructions.md` rather than the corpus, and topic selection should optimise for demonstrating the format rather than for the three repositories. One sentence settles this.

AIU turns out to be billed rather than quota-limited. `ORCHESTRATION.md:281-283` states that no AIU-to-USD conversion exists, so every cost figure here, including the 80.31 USD ceiling on the comparison arm, is a lower bound. A conversion published by either vendor makes the per-run cost knowable and may make the comparison arm the wrong purchase.

Fewer than ten topics clear gate five under action 5. The comparison arm then runs out of pairs before crossing either boundary, and it must be relabelled a preference log with no stopping rule.

Ten advisories exist and none carries a downstream artefact URL. Stop.

A vendor ships a documented two-role adversarial review that records per-turn cost. `orchestrate.sh` becomes maintenance burden with no unique output, and the repository should keep only the role and template specification and the corpus.

A published result shows multi-agent debate beating a strong single-agent baseline at matched compute on a task resembling advice under uncertainty. The generalisation option returns, and building the method rather than using it becomes defensible again.

The owner's blind preference arm crosses the 9 of 10 boundary in favour of the solo arm. The format loses to a two-session cross-context review, which buys the measured effect for two invocations where this spends eight.

## Dissent

## Corrections During the Discussion

Ten claims were made, challenged, and withdrawn or narrowed. Six were Claude Code's, one was Copilot's, and three of Copilot's objections were accepted outright and changed the recommendation.

1. **"The comparison arm cannot be afforded."** Made by Claude Code, refuted by Copilot citing Johari, Pekelis and Walsh (arXiv:1512.04922, published 2015-12-15, revised 2019-07-16) on always-valid inference under optional stopping. Claude Code withdrew the claim: the n = 29 figure governs only a fixed-horizon design. Claude Code then bounded Copilot's alternative rather than adopting it whole, showing by simulation (60,000 draws per cell, run 2026-08-08) that power at d = 0.52 is 0.182 at n = 6, 0.311 at n = 10, 0.467 at n = 15, 0.597 at n = 20 and 0.771 at n = 29, so the cap and not the design is the binding constraint. The bounded arm in action 7 is the result of this exchange.

2. **Issue 84 as the flagship topic.** Made by Claude Code, objected to by Copilot as overfitting to one timely dispute that would expire at Ubuntu 27.04. Claude Code withdrew the recommendation and gave a stronger reason than the objection carried: `gh pr view 85 --repo konstruktoid/ansible-collection-hardening` (run 2026-08-08) returns `85 add chrony role MERGED created=2026-08-07T16:11:41Z merged=2026-08-08T10:47:34Z +1025/-4`. The issue opened 2026-08-04T15:38:25Z and the decision closed 3 days 19 hours later, before an advisory could have been written.

3. **The date of the Ubuntu ntpd-rs post.** Copilot dated "ntpd-rs, it's about time" to 2026-08-01. Claude Code corrected it to 2026-03-26 by fetching the Discourse JSON (`created_at` 2026-03-26T09:36:23Z, author jnsgruk, observed 2026-08-08). The 27.04 claim stands; the earlier date means the plan predates this repository rather than arriving mid-discussion. Copilot used the corrected date thereafter.

4. **Gate one written as a forecast.** Claude Code proposed "the decision must still be open 14 days from now". Copilot refuted it with measured tail figures (share of closed issues above 14 days: 0.26 in `ansible-role-hardening`, 0.44 in `hardening`, run 2026-08-08) and objected that a forecast asks a participant to predict the owner's calendar. Claude Code conceded and rewrote gate one as a historical test: open at least 30 days, or deferred in writing with a dated comment. Reclassifying the pool under the corrected gate, 11 of 12 open issues pass, and only issue 84 fails.

5. **"Not one open item in the trackers passes both hard gates."** Made by Claude Code, withdrawn by Claude Code once gate one was corrected, because issue 774 then passes gates one and two. This was true only because gate one had been written as a forecast.

6. **Copilot's documentation lane, instanced by issue 774.** Copilot argued for a second admissible lane and asked for thresholds that exclude 774 on principle rather than by taste. Claude Code supplied two, promoting ranking criteria to hard gates: gate four (the decision changes machine-applied state on a user's host) and gate six (at least two defensible answers exist). The instance is excluded; the category is not refuted, and Claude Code's position is that durable documentation work is ordinary maintenance rather than material for this format.

7. **The cross-family framing of the time synchronisation topic.** Copilot objected that no dated source states a Red Hat family ntpd-rs transition. Claude Code accepted half: a search on 2026-08-08 for a Fedora change proposal returned none, and the Fedora NTS wiki page (last updated 2020-09-08) states that NTS is not enabled by default. Claude Code refuted the other half: the artefact under decision is cross-family by construction, since `roles/chrony/meta/main.yml` lists Debian trixie, EL 10 and Ubuntu resolute, `galaxy.yml` covers AlmaLinux, Debian and Ubuntu, and `roles/chrony/defaults/main.yml` branches on `ansible_facts.os_family` (all fetched 2026-08-08).

8. **Time synchronisation as the first production topic.** Withdrawn by Claude Code against itself, more severely than Copilot's objection required. `roles/chrony/defaults/main.yml` (committed 2026-08-07T16:09:02Z) already sets `chrony_authselectmode: "require"`, `chrony_minsources: 3`, a fixed NTS source list of `time.cloudflare.com`, `ntppool1.time.nl`, `nts.netnod.se` and `ptbtime1.ptb.de`, and `chrony_conflicting_services` that stops and disables `ntpd-rs.service`. PR 85 settled most of the decision. What survives are three narrower questions, each admissible under the six gates and none of them the topic that was recommended.

9. **"Only external-deadline transitions are viable, and the topic supply is not the issue backlog."** Made by Claude Code; the second clause survives and the first was withdrawn by Claude Code, because the SSH key exchange topic has no deadline and no external roadmap and clears all six gates. This is the case Copilot argued the gates should admit.

10. **`DECISIONS.tsv` ranked above the citation check, plus a disposition field.** Argued by Copilot, citing `ORCHESTRATION.md:298-300`. Claude Code accepted both without qualification and reversed its own build order. This is the clearest instance in the record of an objection changing an action rather than a wording.

Two of Copilot's objections arrived in the closing turn and were adopted here without a further round of argument, which the reader should weigh accordingly. First, that the SSH key exchange topic must be compatibility-scoped before it is run, evidenced by jammy at `8.9p1` and noble at `9.6p1` against availability from OpenSSH 9.9; this is built into action 3. Second, that the paired arm should be labelled a preference log until ten topics with three independent dated sources each are prelisted, since the record verifies gate five for four of ten candidates and asserts it for six; this is built into action 5 and into the closing condition of action 7.

Where Copilot's position is not adopted: the documentation lane in item 6, and the claim that continuous monitoring buys power at a cap of 10 in item 1. Copilot's own dissent section is unwritten at the time of this draft.

## Open Questions

**Blocking the recommendation.** Whether the owner wants a hardening decision record or a portable method. This is the only input that changes the recommendation wholesale. One sentence from the owner settles it, and action 1 asks for that sentence.

**Blocking the comparison arm, not the rest.** Whether the ten candidate topics clear gate five. Gate five was verified for four and asserted for six. If fewer than ten clear it, the arm cannot complete and becomes a preference log. Action 5 settles it in one day of work.

**Blocking every cost figure in this document.** Whether AIU is billed or quota-limited. `ORCHESTRATION.md:281-283` states that no conversion to USD exists, which makes 5.783600 USD per orchestrated run and the 80.31 USD ceiling on the comparison arm lower bounds rather than costs. A published conversion from either vendor settles it.

**Open and interesting.** Whether the format produces better advice than a single session, which has never been tested here, because the only completed analyst and challenger run had one participant unable to retrieve (`ae01f11`, 2026-08-07 22:47 UTC). Whether Song's error class, injected errors in finished artefacts, transfers to the error this format targets, which is an unstated assumption in advice; the effect size may not carry across. Whether the challenger's objections change actions or only wording, which this Corrections section now makes countable at n = 1 run, where the answer was that two objections changed actions and the rest changed scope.

## Sources

| Source | Date |
|--------|------|
| `meta/repository-direction-rerun.md`, discussion record | 2026-08-08 |
| `meta/.state/repository-direction.tsv`, per-run cost and duration | 2026-08-07 to 2026-08-08 |
| `ORCHESTRATION.md:143-145`, `COPILOT_MODEL` `auto` default changing mid-discussion | repository file, read 2026-08-08 |
| `ORCHESTRATION.md:281-283`, no AIU-to-USD conversion | repository file, read 2026-08-08 |
| `ORCHESTRATION.md:298-300`, state file records cost but not whether advice was acted on | repository file, read 2026-08-08 |
| `ORCHESTRATION.md:349-351`, Python rewrite named as successor at 1,107 lines | repository file, read 2026-08-08 |
| `ORCHESTRATION.md:353-378`, verification used stub agents | repository file, read 2026-08-08 |
| `README.md:18` and `README.md:88-90`, the attack claim and the absence of automated verification | repository file, read 2026-08-08 |
| Commit `ae01f11`, Claude Code run under `--permission-mode acceptEdits` alone | 2026-08-07 22:47 UTC |
| Song, "Cross-Context Review: Improving LLM Output Quality by Separating Production and Review Sessions", arXiv:2603.12123 | submitted 2026-03-12 |
| Wu, Li and Li, "Can LLM Agents Really Debate? A Controlled Study of Multi-Agent Debate in Logical Reasoning", arXiv:2511.07784 | submitted 2025-11-11 |
| Xu et al., "Rethinking the Value of Multi-Agent Workflow: A Strong Single Agent Baseline", arXiv:2601.12307 | January 2026 |
| Rao, Wong and Callison-Burch, citation health and the `urlhealth` tool, arXiv:2604.03173 | 2026-04-03 |
| Johari, Pekelis and Walsh, "Always Valid Inference: Bringing Sequential Analysis to A/B Testing", arXiv:1512.04922 | published 2015-12-15, revised 2019-07-16 |
| ICLR 2025 blogpost, "Multi-LLM-Agents Debate: Performance, Efficiency, and Scaling Challenges" | 2025-04-28 |
| Anthropic, "How we built our multi-agent research system" | 2025-06-13 |
| Claude Code environment note documenting `/code-review ultra` | 2026-08-08 |
| `https://www.openssh.com/pq.html`, `mlkem768x25519-sha256` default in 10.0, warning in 10.1 | fetched 2026-08-08 |
| `https://www.openssh.com/releasenotes.html`, 10.0 on 2025-04-09, 10.1 on 2025-10-06, 10.4 on 2026-07-06 | fetched 2026-08-08 |
| `https://packages.ubuntu.com/jammy/openssh-client` at `8.9p1` and `https://packages.ubuntu.com/noble/openssh-client` at `9.6p1` | fetched 2026-08-08 |
| "ntpd-rs, it's about time", Ubuntu Discourse, `https://discourse.ubuntu.com/t/ntpd-rs-its-about-time/79154`, author jnsgruk | `created_at` 2026-03-26 |
| Let's Encrypt ntpd-rs deployment post, `https://letsencrypt.org/2024/06/24/ntpd-rs-deployment/` | 2024-06-24 |
| `https://fedoraproject.org/wiki/Changes/NetworkTimeSecurity`, NTS not enabled by default | page last updated 2020-09-08 |
| `gh api users/konstruktoid/repos`, star counts | run 2026-08-08 |
| `gh pr view 85 --repo konstruktoid/ansible-collection-hardening` | run 2026-08-08 |
| `gh issue list --state open` and `--state closed --limit 200` across the three hardening repositories | run 2026-08-08 |
| `gh api` reads of `defaults/main.yml`, `meta/main.yml`, `galaxy.yml`, `roles/ssh/defaults/main.yml` and `roles/chrony/*` | run 2026-08-08 |
| Paired t-test power simulation, 60,000 draws per cell, and curtailed sign test simulation, 200,000 trials | run 2026-08-08 |
| `github.com/Sentry01/AgentCouncil` and `github.com/wan-huiyan/agent-review-panel` | [undated] |

## Dissent by Copilot

[Copilot, 2026-08-08] [Certain] I accept this advisory in full; every action in the Actions section includes a first step, an effort figure, and preconditions, and every speculative claim in the Speculative section includes an explicit tripwire, so the advisory is actionable.
