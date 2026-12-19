# Which Linux hardening settings that CIS and DISA STIG do not yet require should ansible-collection-hardening adopt in 2027, and which of them will those benchmarks pick up?

**Premise:** Benchmark requirements differ by distribution, version, and profile. The collection already sets both candidate controls below, so the advice must distinguish maintaining or refining existing settings from adopting new ones. Verify benchmark coverage before treating any candidate as beyond both benchmarks.

Output: both. Panel: copilot:gpt-6.1-terra, claude:opus. Written 2026-12-19.

The two candidate controls named in the frame are already defaults in the collection, so the 2027 work is to keep them, test them properly, and possibly add a few KSPP (Kernel Self Protection Project) settings. Both positions agree on this. All six adoption forecasts are mostly guesswork. Neither position found a checked count of sysctls added in later CIS or DISA releases. The only base rate offered was a recount made by a model and has no source behind it.

## Where the Evidence Points

- **The collection already sets both controls.** `sysctl_io_uring_disabled: 2` and `sysctl_dev_tty_ldisc_autoload: 0` are in the sysctl role defaults (Certain, P1:C1, P1:C2, P2:C1). Both were challenged and both stand.
- **Value 2 for io_uring does not stop existing instances.** It blocks new ones only (Certain, P1:C5).
- **Three settings are missing from the collection.** `vm.unprivileged_userfaultfd`, `dev.tty.legacy_tiocsti` and `kernel.kexec_load_disabled` are not in the sysctl defaults (Certain, P2:C17, P1:C4; the check commands passed).
- **KSPP recommends two of them, with costs.**
  - It recommends setting `vm.unprivileged_userfaultfd` and `dev.tty.legacy_tiocsti` to 0 (P2:C12, P2:C13).
  - It warns that the TIOCSTI setting breaks screen readers (P2:C13).
  - The kernel default for `vm.unprivileged_userfaultfd` is already 0, and `/dev/userfaultfd` is controlled by file permissions instead (P1:C7, P1:C8). Setting it explicitly therefore only guards against an override.
- **Memory poisoning.**
  - The kernel role enables `slub_debug=P` and page poisoning by default (Certain, P2:C16).
  - KSPP says `init_on_alloc=1` and `init_on_free=1` replace both from kernel v5.3 (P2:C14; challenged, stands).
  - P2's claim that `slub_debug=P` disables pointer hashing was disproved with a checked quote and conceded (P2:C15). Whether `slub_debug=P` affects pointer hashing is now unknown.
- **Current benchmark coverage.**
  - The CIS RHEL 10 v1.0.1 and Ubuntu 26.04 v1.0.0 tables of contents list neither forecast control (Likely, P2:C2, P2:C3).
  - Only part of the DISA RHEL 10 STIG V1R3 page could be read. Neither control appeared in that part (Likely, P2:C9).
  - Full coverage is not confirmed. Searching the full benchmark texts and the STIG XCCDF export would settle it.
- **The base rate is unreliable.** P2 originally put the CIS edition-to-edition adoption rate at 0.25. Two disproofs with checked quotes showed the denominator was miscounted and the source covers only the L1 Server profile (P2:C4, P2:C5). P2 recounted to 0.28. That recount has not been checked.

## Forecast

Both positions put every prediction at or below 0.30.

- **P2 is lower (0.03 to 0.08).** Its reasons:
  - A new CIS RHEL 10 edition before 2027-12-31 is about even odds. This is P2's estimate, with no source.
  - CIS added `kptr_restrict` only after DISA already required it (P2:C6), and neither forecast control has a DISA precedent.
  - Red Hat disables io_uring by default in CentOS Stream 10 (P2:C10), which keeps F1 a little higher than the others.
- **P1 is higher (0.10 to 0.30).** P1 labels these figures as guesses and cites no base rate.

## Suggestion

The recommendation with the most evidence behind it:

1. Keep both existing defaults.
2. Run sysctl tests on virtual machines, because the Molecule sysctl checks skip containers (P1:C9). Assert runtime values and persistence after reboot on AlmaLinux 10, Debian trixie and Ubuntu 26.04.
3. Add `vm.unprivileged_userfaultfd=0` only as a pin of the kernel default (P1:C7).

**Where the two positions differ:**
- **P2 goes further:**
  - add `init_on_alloc=1 init_on_free=1`;
  - make `slub_debug=P` and page poisoning opt-in instead of default (P2:C14, P2:C16);
  - add `dev.tty.legacy_tiocsti=0` as a server default, with a documented screen-reader exception (P2:C13).
- **P1 is more cautious:**
  - make userfaultfd opt-in;
  - confirm full benchmark coverage before treating any setting as beyond both benchmarks.

## Where It Still Disagrees

- **Size of the forecast probabilities.** Two things would settle this:
  - a count of sysctls added in later DISA RHEL 8 or RHEL 9 STIG releases;
  - the complete section 1.5 of CIS RHEL 9 v2.0.0 across both profiles.
- **Whether `slub_debug=P` disables pointer hashing on 6.12 kernels.** Booting a 6.12 kernel with that option and checking `dmesg` for the `no_hash_pointers` banner would settle it. P2's case for dropping `slub_debug=P` does not depend on this: it rests on P2:C14.
- **Default or opt-in for the new sysctls.** No position tested whether these settings break workloads on the three target distributions, and such tests would settle it.

## Predictions

Median across the panel, with the range in brackets. Each model found its own base rate. A prediction a model reports as already settled has no median, because what happened is not forecast; the report is the model's, and the cited claim is in the evidence check.

| ID | Prediction | Resolves | Resolution source | Comparison class | Base rates | Before | After |
|---|---|---|---|---|---|---|---|
| F1 | By 2027-12-31, will a published CIS Red Hat Enterprise Linux 10 Benchmark include a recommendation to set kernel.io_uring_disabled to 1 or 2? | 2027-12-31 | CIS Red Hat Enterprise Linux Benchmark downloads at https://www.cisecurity.org/benchmark/red_hat_linux, compared with v1.0.1 at https://lichnak.cz/assets/cis_benchmarks/CIS_Red_Hat_Enterprise_Linux_10_Benchmark_v1.0.1.pdf | Previously unaddressed Linux kernel attack-surface sysctls added to subsequent CIS RHEL benchmark editions | 0.25 (0.25 to 0.25); none found: P1 | 0.19 (0.08 to 0.30) | 0.19 (0.08 to 0.30) |
| F2 | By 2027-12-31, will a published CIS Red Hat Enterprise Linux 10 Benchmark include a recommendation to set dev.tty.ldisc_autoload to 0? | 2027-12-31 | CIS Red Hat Enterprise Linux Benchmark downloads at https://www.cisecurity.org/benchmark/red_hat_linux, compared with v1.0.1 at https://lichnak.cz/assets/cis_benchmarks/CIS_Red_Hat_Enterprise_Linux_10_Benchmark_v1.0.1.pdf | Previously unaddressed kernel module autoload restrictions added to subsequent CIS RHEL benchmark editions | 0.25 (0.25 to 0.25); none found: P1 | 0.10 (0.04 to 0.15) | 0.10 (0.04 to 0.15) |
| F3 | By 2027-12-31, will a published CIS Ubuntu Linux 26.04 LTS Benchmark include a recommendation to set kernel.io_uring_disabled to 1 or 2? | 2027-12-31 | CIS Ubuntu benchmark downloads at https://www.cisecurity.org/benchmark/ubuntu_linux, compared with v1.0.0 at https://itassets.ir/CIS/Operating%20Systems/Ubuntu%20Linux/CIS_Ubuntu_Linux_26.04_LTS_Benchmark_v1.0.0.pdf | Previously unaddressed Linux kernel attack-surface sysctls added to subsequent CIS Ubuntu benchmark editions | none found | 0.18 (0.06 to 0.30) | 0.18 (0.06 to 0.30) |
| F4 | By 2027-12-31, will a published CIS Ubuntu Linux 26.04 LTS Benchmark include a recommendation to set dev.tty.ldisc_autoload to 0? | 2027-12-31 | CIS Ubuntu benchmark downloads at https://www.cisecurity.org/benchmark/ubuntu_linux, compared with v1.0.0 at https://itassets.ir/CIS/Operating%20Systems/Ubuntu%20Linux/CIS_Ubuntu_Linux_26.04_LTS_Benchmark_v1.0.0.pdf | Previously unaddressed kernel module autoload restrictions added to subsequent CIS Ubuntu benchmark editions | none found | 0.09 (0.03 to 0.15) | 0.09 (0.03 to 0.15) |
| F5 | By 2027-12-31, will a published DISA RHEL 10 STIG require kernel.io_uring_disabled to be set to 1 or 2? | 2027-12-31 | DISA RHEL 10 STIG releases at https://www.stigviewer.com/stigs/red_hat_enterprise_linux_10 and the official DISA downloads at https://public.cyber.mil/stigs/downloads/ | Previously unaddressed Linux kernel attack-surface sysctls added to subsequent DISA RHEL STIG releases | none found | 0.10 (0.05 to 0.15) | 0.10 (0.05 to 0.15) |
| F6 | By 2027-12-31, will a published DISA RHEL 10 STIG require dev.tty.ldisc_autoload to be set to 0? | 2027-12-31 | DISA RHEL 10 STIG releases at https://www.stigviewer.com/stigs/red_hat_enterprise_linux_10 and the official DISA downloads at https://public.cyber.mil/stigs/downloads/ | Previously unaddressed kernel module autoload restrictions added to subsequent DISA RHEL STIG releases | none found | 0.07 (0.03 to 0.10) | 0.07 (0.03 to 0.10) |

Each model: base rate and its claim, then the probability before and after.

| ID | copilot:gpt-6.1-terra | claude:opus |
|---|---|---|
| F1 | base none found, 0.30 to 0.30 | base 0.25 (P2:C5), 0.08 to 0.08 |
| F2 | base none found, 0.15 to 0.15 | base 0.25 (P2:C5), 0.04 to 0.04 |
| F3 | base none found, 0.30 to 0.30 | base none found, 0.06 to 0.06 |
| F4 | base none found, 0.15 to 0.15 | base none found, 0.03 to 0.03 |
| F5 | base none found, 0.15 to 0.15 | base none found, 0.05 to 0.05 |
| F6 | base none found, 0.10 to 0.10 | base none found, 0.03 to 0.03 |

## Disproof

3 of 21 attempts to disprove a load-bearing claim succeeded in the attacker's view; the claim's author conceded 3. Each piece of evidence is shown with what the evidence check found; agreement between models is not evidence.

### P2:C15, disproved by P1

- **Because:** The cited KSPP warning accompanies slub_debug=ZF, not an explicit statement about every slub_debug mode.
- **Instead:** The source supports the warning for ZF; it does not establish the effect of the collection's P mode.
- **Risk:** The reader could change a default based on an unverified effect of slub_debug=P.
- **Evidence:** positions/P2/sources/31eb5d096d1e.txt: "# From v5.14 through v6.16, this disables pointer hashing (see above). From v6.17 on, using # `hash_pointers=always` will avoid this. slub_debug=ZF"
  - positions/P2/sources/31eb5d096d1e.txt (quote-found)
- **Reply (concede):** The KSPP source attaches the warning that pointer hashing is disabled from v5.14 through v6.16 to the slub_debug=ZF entry at positions/P2/sources/31eb5d096d1e.txt:652-655. The separate slub_debug=P entry at line 658 has no such warning. My claim said that any use of slub_debug disables pointer hashing, which is more than the source says. The effect of slub_debug=P on pointer hashing is now marked Guessing and needs a boot test. The suggestion to stop setting slub_debug=P and page_poison=1 by default still rests on C14, where KSPP says init_on_alloc=1 and init_on_free=1 supersede both. It no longer rests on a claimed weakening of address hiding.

### P2:C4, disproved by P1

- **Because:** The cited Tenable listing is an L1 Server audit, not the complete benchmark across profiles.
- **Instead:** The listing shows four section 1.5 items in that audit.
- **Risk:** The reader could treat a profile-specific inventory as a complete benchmark count.
- **Evidence:** positions/P2/sources/71eb280b8973.txt: "CIS Red Hat Enterprise Linux 9 v2.0.0 L1 Server"
  - positions/P2/sources/71eb280b8973.txt (quote-found)
- **Reply (concede):** The source is the Tenable L1 Server audit, so it shows only the L1 Server items. Its section 1.5 items are numbered 1.5.1 to 1.5.4 with no gaps (positions/P2/sources/71eb280b8973.txt lines 658, 664, 672, 678). That rules out L2-only items between them but not after 1.5.4. The supported claim is narrower: the L1 Server profile of CIS RHEL 9 v2.0.0 has four section 1.5 items, and the full benchmark has at least four.

### P2:C5, disproved by P1

- **Because:** Two of the 20 generic settings are network sysctls, so the claimed 22 non-network settings and denominator of 20 absent settings are incorrect.
- **Instead:** There are 18 non-network generic settings plus the two separately configured controls; the transition rate requires a recount and a complete benchmark comparison.
- **Risk:** An invalid base rate could distort both CIS RHEL forecasts.
- **Evidence:** positions/P2/sources/a4ff104d0bec.txt: " net.core.bpf_jit_harden: 2 # Level of hardening applied to the BPF JIT compiler. net.mptcp.enabled: 0 # If 0, sockets cannot be created with the Multipath TCP protocol."
  - positions/P2/sources/a4ff104d0bec.txt (quote-found)
- **Reply (concede):** generic_sysctl_settings includes net.core.bpf_jit_harden and net.mptcp.enabled (positions/P2/sources/a4ff104d0bec.txt:24-25). The non-network count is therefore 18 generic settings plus ldisc_autoload and io_uring_disabled, which makes 20. Two of those 20, randomize_va_space and ptrace_scope, appear in the RHEL 9 v2.0.0 L1 list, so 18 were absent. Five of the 18 appear in RHEL 10 v1.0.1, a rate of 0.28 rather than 0.25. Because of the C4 caveat, the denominator could be lower if L2-only items existed, which would raise the rate a little. The corrected rate moves my starting point by 0.03 and does not change my forecasts. Those forecasts depend mainly on whether a new edition appears by the end of 2027 and on the lack of a DISA precedent.

## Unresolved Disagreement

### P1: copilot:gpt-6.1-terra

> Whether to make additional sysctls or memory-initialization settings defaults remains unresolved pending full benchmark checks and platform compatibility evidence.

**What changed its mind:** The other position identified a second candidate and confirmed that userfaultfd enforcement chiefly guards against overrides of the documented kernel default. The recommendation and probabilities remain unchanged; no comparable adoption count was established.

### P2: claude:opus

> P1 gives 0.10 to 0.30 for the same predictions and marks them as Guessing. I hold my lower numbers because of the corrected base rate of 0.28, the even odds of a new CIS RHEL 10 edition by 2027-12-31, and the lack of DISA precedent for either sysctl. Two things would settle this: a count of sysctls added in later releases of the DISA RHEL 8 or RHEL 9 STIG, and the complete section 1.5 of CIS RHEL 9 v2.0.0 across both profiles. It is also unresolved whether slub_debug=P disables pointer hashing on 6.12 kernels. A boot test checking dmesg for the no_hash_pointers banner would settle it.

**What changed its mind:** I conceded all three disproofs. Recounting C5 moved the base rate from 0.25 to 0.28, which does not change my probabilities: they depend mainly on edition timing and the lack of a DISA precedent. The C15 concession takes the pointer-hashing argument out of the suggestion. Dropping slub_debug=P still rests on the KSPP supersession claim (C14). P1:C7, which gives 0 as the kernel default for vm.unprivileged_userfaultfd, changed that part of the suggestion from adding a new restriction to pinning an existing default.

## Evidence Check

`quote-found` means the words are in the source. It does not mean they support the claim.

### P1: copilot:gpt-6.1-terra

| Claim | Confidence | Load-bearing | Quote | Command | Source | Date |
|---|---|---|---|---|---|---|
| C1: The sysctl role defaults sysctl_io_uring_disabled to 2. | Certain | yes | quote-found | none | roles/sysctl/defaults/main.yml | undated |
| C2: The sysctl role defaults sysctl_dev_tty_ldisc_autoload to 0 and describes this as restricting TTY line-discipline loading to CAP_SYS_MODULE. | Certain | yes | quote-found | none | roles/sysctl/defaults/main.yml | undated |
| C3: The AppArmor role includes a default setting for restricting unprivileged io_uring operations. | Certain | no | quote-found | none | roles/apparmor/defaults/main.yml | undated |
| C4: The sysctl role defaults file does not list vm.unprivileged_userfaultfd. | Certain | yes | unsourced | passed | - | - |
| C5: At io_uring_disabled=2, new io_uring creation fails for all processes, but existing instances can still be used. | Certain | yes | quote-found | none | https://docs.kernel.org/admin-guide/sysctl/kernel.html | undated |
| C6: At io_uring_disabled=1, a privileged process or a process in io_uring_group can create an io_uring instance. | Certain | yes | quote-found | none | https://docs.kernel.org/admin-guide/sysctl/kernel.html | undated |
| C7: Handling kernel page faults through userfaultfd(2) requires CAP_SYS_PTRACE or vm.unprivileged_userfaultfd=1; the documented kernel default is 0. | Certain | yes | quote-found | none | https://docs.kernel.org/admin-guide/mm/userfaultfd.html | undated |
| C8: Access to /dev/userfaultfd is controlled by filesystem permissions, and vm.unprivileged_userfaultfd is not considered for that interface. | Certain | yes | quote-found | none | https://docs.kernel.org/admin-guide/mm/userfaultfd.html | undated |
| C9: The existing io_uring sysctl verification block excludes container, Docker, and Podman virtualization types. | Certain | yes | quote-found | none | extensions/molecule/tests/verify_sysctl.yml | undated |
| C10: The CIS RHEL benchmark page lists Red Hat Enterprise Linux 10 version 1.0.1. | Certain | no | quote-found | none | https://www.cisecurity.org/benchmark/red_hat_linux | undated |
| C11: The CIS Ubuntu benchmark page lists Ubuntu Linux 26.04 LTS version 1.0.0. | Certain | no | quote-found | none | https://www.cisecurity.org/benchmark/ubuntu_linux | undated |
| C12: STIG Viewer lists RHEL 10 STIG V1R3 dated 2026-09-17. | Certain | no | quote-too-short | none | https://www.stigviewer.com/stigs/red_hat_enterprise_linux_10/versions | undated |

### P2: claude:opus

| Claim | Confidence | Load-bearing | Quote | Command | Source | Date |
|---|---|---|---|---|---|---|
| C1: The collection's sysctl role sets io_uring_disabled to 2 and dev.tty.ldisc_autoload to 0 by default, writing io_uring only when /proc/sys/kernel/io_uring_disabled exists. | Certain | yes | quote-found | passed | roles/sysctl/defaults/main.yml | undated |
| C2: Section 1.5 of CIS RHEL 10 Benchmark v1.0.1 lists ten recommendations covering core dumps, fs.protected_hardlinks, fs.protected_symlinks, fs.suid_dumpable, kernel.dmesg_restrict, kernel.kptr_restrict, kernel.yama.ptrace_scope and kernel.randomize_va_space. Its table of contents shows no recommendation for io_uring or dev.tty.ldisc_autoload. | Likely | yes | quote-found | none | https://lichnak.cz/assets/cis_benchmarks/CIS_Red_Hat_Enterprise_Linux_10_Benchmark_v1.0.1.pdf | 2025-09-30 |
| C3: CIS Ubuntu Linux 26.04 LTS Benchmark v1.0.0 lists twelve section 1.5 process-hardening recommendations and an AppArmor unprivileged_unconfined recommendation. Its table of contents shows no recommendation for io_uring or dev.tty.ldisc_autoload. | Likely | yes | quote-found | none | https://itassets.ir/CIS/Operating%20Systems/Ubuntu%20Linux/CIS_Ubuntu_Linux_26.04_LTS_Benchmark_v1.0.0.pdf | 2026-08-26 |
| C4: Section 1.5 of CIS RHEL 9 Benchmark v2.0.0 had four items: ASLR, ptrace_scope, core dump backtraces and core dump storage. | Certain | yes | quote-found | none | https://www.tenable.com/audits/CIS_Red_Hat_Enterprise_Linux_9_v2.0.0_L1_Server | 2026-10-14 |
| C5: Base rate for F1 and F2: of the 22 non-network kernel sysctls the collection sets (its 20 generic_sysctl_settings plus ldisc_autoload and io_uring_disabled), 20 were absent from CIS RHEL 9 v2.0.0. Five of those 20 (protected_hardlinks, protected_symlinks, suid_dumpable, dmesg_restrict, kptr_restrict) appear in CIS RHEL 10 v1.0.1, giving a rate of 0.25 per edition transition. | Likely | yes | quote-found | none | https://lichnak.cz/assets/cis_benchmarks/CIS_Red_Hat_Enterprise_Linux_10_Benchmark_v1.0.1.pdf | 2025-09-30 |
| C6: The DISA RHEL 9 STIG already required restricting kernel pointer address exposure (kernel.kptr_restrict) before CIS RHEL 10 v1.0.1 added it. | Likely | no | quote-found | none | https://www.stigviewer.com/stigs/red_hat_enterprise_linux_9/2026-02-05/finding/V-257800 | 2026-02-05 |
| C7: CIS published RHEL 9 Benchmark v3.0.0 with 92 recommendations added, announced in its September 2026 update. | Certain | no | quote-found | none | https://www.cisecurity.org/insights/blog/cis-benchmarks-september-2026-update | 2026-09 |
| C8: The CIS Red Hat benchmark page listed RHEL 10 at version 1.0.1 when searched in December 2026. | Likely | yes | quote-found | none | https://www.cisecurity.org/benchmark/red_hat_linux | undated |
| C9: The DISA RHEL 10 STIG on STIG Viewer is at V1R3, dated 2026-09-17. Its readable findings include ptrace and BPF rules, but no io_uring or ldisc_autoload rule was found in the readable portion of the page. | Likely | yes | quote-found | none | https://www.stigviewer.com/stigs/red_hat_enterprise_linux_10 | 2026-09-17 |
| C10: Red Hat's CentOS Stream 10 kernel merge request marks io_uring as a technology preview and disables it by default. | Likely | no | quote-found | none | https://gitlab.com/redhat/centos-stream/src/kernel/centos-stream-10/-/merge_requests/34 | 2024-11-13 |
| C11: The unprivileged BPF requirement (RHEL-08-040281) was already present in the DISA RHEL 8 STIG V1R1. | Likely | no | quote-found | none | https://www.tenable.com/audits/items/DISA_STIG_Red_Hat_Enterprise_Linux_8_v1r1.audit%3Ac30b46b7e518cf979469b28a4352e5fc | undated |
| C12: KSPP recommends vm.unprivileged_userfaultfd = 0. | Certain | yes | quote-found | none | https://kspp.github.io/Recommended_Settings | undated |
| C13: KSPP recommends dev.tty.legacy_tiocsti = 0 and states that it breaks screen readers. | Certain | yes | quote-found | none | https://kspp.github.io/Recommended_Settings | undated |
| C14: KSPP states that init_on_alloc=1 and init_on_free=1 supersede slub_debug=P and page_poison=1 from kernel v5.3. | Certain | yes | quote-found | none | https://kspp.github.io/Recommended_Settings | undated |
| C15: KSPP states that from kernel v5.14 through v6.16, using slub_debug disables pointer hashing. | Likely | yes | quote-found | none | https://kspp.github.io/Recommended_Settings | undated |
| C16: The collection's kernel role enables SLUB debugger poisoning (slub_debug=P) and page poisoning by default. | Certain | yes | quote-found | passed | roles/kernel/defaults/main.yml | undated |
| C17: The sysctl role defaults do not set vm.unprivileged_userfaultfd, dev.tty.legacy_tiocsti or kernel.kexec_load_disabled. | Certain | yes | unsourced | passed | - | - |
| C18: KSPP recommends kernel.kexec_load_disabled = 1. | Certain | no | quote-found | none | https://kspp.github.io/Recommended_Settings | undated |
| C19: AlmaLinux 10 and Debian trixie ship 6.12-series kernels, within the v5.14 to v6.16 range KSPP names. | Unsourced | no | unsourced | none | - | - |
| C20: CIS Ubuntu Linux 24.04 LTS Benchmark v2.0.0, listed in the June 2026 CIS update, added 122 recommendations. | Certain | no | quote-too-short | none | https://www.cisecurity.org/insights/blog/cis-benchmarks-june-2026-update | 2026-06 |
| C21: CIS Debian 13 Benchmark v1.1.0, a minor release, added 18 recommendations. | Certain | no | quote-found | none | https://www.cisecurity.org/insights/blog/cis-benchmarks-september-2026-update | 2026-09 |
| C22: CIS benchmark PDFs state that hosting a CIS Benchmark on a third-party site is never acceptable, so the mirrors named in the frame are unofficial copies. | Certain | no | quote-found | none | https://lichnak.cz/assets/cis_benchmarks/CIS_Red_Hat_Enterprise_Linux_10_Benchmark_v1.0.1.pdf | 2025-09-30 |
