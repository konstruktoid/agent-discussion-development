## Answers

The question's premise is partly outdated. The collection already sets both candidate controls by default: `sysctl_io_uring_disabled: 2` and `sysctl_dev_tty_ldisc_autoload: 0` [C1]. For 2027, the decision-relevant work is to fix one existing default that weakens the system on 6.12-series kernels, and to add two sysctls that the collection does not set [C14, C15, C16, C17].

**Controls absent from the collection and from the benchmarks.** The collection does not set `vm.unprivileged_userfaultfd`, `dev.tty.legacy_tiocsti` or `kernel.kexec_load_disabled` (Certain, [C17]). The Kernel Self Protection Project (KSPP) recommends setting the first two to 0 [C12, C13]. Neither appears in the process-hardening section of CIS RHEL 10 v1.0.1 [C2] or CIS Ubuntu 26.04 v1.0.0 [C3]. In the part of the DISA RHEL 10 STIG V1R3 that I could read, neither appears either [C9] (Likely: the page was truncated, so check the full XCCDF export). `kernel.kexec_load_disabled` is in KSPP's list [C18]. I did not confirm whether DISA RHEL 10 requires it.

**Existing settings to retain or refine.** Keep `io_uring_disabled=2` and `ldisc_autoload=0`. Neither CIS RHEL 10 [C2], CIS Ubuntu 26.04 [C3] nor the visible DISA RHEL 10 rules [C9] require them. Red Hat already ships io_uring disabled by default on RHEL 10 [C10], so setting it costs nothing on AlmaLinux 10. Refine the kernel role. It enables `slub_debug=P` and `page_poison=1` by default [C16]. KSPP says `init_on_alloc=1`/`init_on_free=1` supersede both [C14], and that from v5.14 through v6.16, `slub_debug` disables pointer hashing [C15]. AlmaLinux 10 and Debian trixie ship 6.12-series kernels. That kernel series is a prior I did not source [C19], and `uname -r` on each target confirms it. On those kernels, the current default probably weakens kernel address hiding.

**Benefit and compatibility costs.** Setting `legacy_tiocsti=0` breaks screen readers, according to KSPP [C13]. It should therefore be on by default on servers and documented as an exception for accessibility workstations. Setting `unprivileged_userfaultfd=0` affects unprivileged users of userfaultfd, such as some live-migration and checkpoint tools (Guessing: no source consulted). `init_on_free=1` has a memory-throughput cost that I did not measure.

**Defaults, opt-ins and tests.** Follow the existing io_uring pattern: stat the `/proc/sys` path, write the sysctl only when it exists, and assert both the `systemd-sysctl --cat-config` and runtime values in Molecule [C1]. For the kernel command line, assert `/proc/cmdline` after reboot in the AlmaLinux 10, Debian trixie and Ubuntu 26.04 scenarios.

**Evidence for adoption forecasts.** The last CIS RHEL template change added kernel sysctls. Section 1.5 of RHEL 9 v2.0.0 had four items [C4]. RHEL 10 v1.0.1 has ten, with five new sysctls [C2]. That gives my base rate [C5]. The added sysctls (for example `dmesg_restrict` and `kptr_restrict`) were already DISA RHEL 9 requirements [C6]. CIS was catching up to DISA, not leading it. Neither io_uring nor ldisc_autoload has that DISA precedent [C9]. CIS's most recent large rewrites were RHEL 9 v3.0.0, with 92 recommendations added [C7], and Ubuntu 24.04 v2.0.0, with 122 added [C20]. They were published during 2026, before Ubuntu 26.04 v1.0.0 [C3], which still lacks both controls. In my DISA reference case, the unprivileged-BPF rule was present at RHEL 8 STIG V1R1 [C11], which suggests DISA adds kernel sysctls at first release more often than later. I found no count of later additions.

## Forecast

- **F1 (CIS RHEL 10 adds io_uring by 2027-12-31): 0.08.** I start from a 0.25 per-edition rate [C5]. CIS RHEL 10 was still at v1.0.1 in late 2026 [C8]. The RHEL 9 cycle from v2.0.0 to v3.0.0 took about two years [C4, C7], so a new major edition before the end of 2027 is roughly even odds. Without a DISA precedent [C9], the conditional rate falls well below 0.25. The RHEL 10 vendor default [C10] gives CIS an easy audit-only rule, which keeps the probability above 0.05.
- **F2 (CIS RHEL 10 adds ldisc_autoload): 0.04.** The same reasoning applies, with no vendor default and lower visibility than io_uring.
- **F3 (CIS Ubuntu 26.04 adds io_uring): 0.06.** v1.0.0 was published in 2026 [C3]. A minor release by 2027-12-31 is plausible. Comparable minor releases add few items: Debian 13 v1.1.0 added 18 recommendations [C21]. On Ubuntu, CIS covers unprivileged restriction through AppArmor sysctls [C3].
- **F4 (CIS Ubuntu 26.04 adds ldisc_autoload): 0.03.**
- **F5 (DISA RHEL 10 adds io_uring): 0.05.** DISA releases roughly quarterly (V1R3 dated 2026-09-17 [C9]). The precedent suggests that kernel sysctls enter at V1R1 [C11]. The RHEL default of 2 [C10] makes a rule possible, but DISA does not need one.
- **F6 (DISA RHEL 10 adds ldisc_autoload): 0.03.**

The resolution sources for F1 to F4 name third-party PDF mirrors. CIS's own text in those files says "It is NEVER acceptable to host a CIS Benchmark in ANY format" on a third-party site [C22]. Treat the mirrors as unofficial copies and resolve against CIS WorkBench.

## Suggestion

In the 2027 release, change the kernel role defaults:

1. Add `init_on_alloc=1 init_on_free=1` through the same GRUB drop-in and grubby paths used for `page_poison`.
2. Set `slub_debugger_poisoning: false` and `enable_page_poisoning: false` by default [C14, C15, C16]. Keep them as opt-in variables for sites that must match a STIG check, if one requires them. I did not verify whether DISA RHEL 10 requires `page_poison` or `slub_debug` (Guessing; check the RHEL 10 STIG XCCDF for `page_poison`).
3. Add Molecule assertions on `/proc/cmdline`. Then add `vm.unprivileged_userfaultfd: 0` and `dev.tty.legacy_tiocsti: 0` to the sysctl role, guarded by `/proc/sys` existence as io_uring already is [C1, C12, C13]. Document the screen-reader exception for `legacy_tiocsti`.

## What Would Change This

- If a full-text search of the DISA RHEL 10 STIG V1R3 export finds `io_uring` or `ldisc`, F5 or F6 resolves early and the CIS forecasts rise.
- If CIS publishes a RHEL 10 v2.0.0 draft on WorkBench that contains either sysctl, F1 or F2 rises sharply.
- If `slub_debug` does not disable pointer hashing on the 6.12 kernels these distributions ship, the suggestion becomes a lower-priority cleanup. Test this by booting with `slub_debug=P` and checking `dmesg` for the `no_hash_pointers` banner.
- If DISA RHEL 10 requires `slub_debug=P` or `page_poison=1`, keep them on by default for that profile.
