## Answers

**Retain and refine the existing controls; do not describe them as new adoptions.** The sysctl role defaults to `kernel.io_uring_disabled=2` and `dev.tty.ldisc_autoload=0` [C1] [C2]. The separate AppArmor role also configures an io_uring restriction [C3].

**New candidate:** Add an opt-in `vm.unprivileged_userfaultfd=0` setting, conditional on the key existing. It is absent from the sysctl defaults [C4]. Its status in the applicable CIS and DISA editions remains unverified, so it is a candidate beyond both benchmarks, not a confirmed example.

**Benefits and costs:** Certain: io_uring value `2` prevents creation of new instances but does not stop existing ones [C5]. Value `1` permits privileged processes or members of the configured group to create them [C6]. The TTY setting restricts line-discipline autoloading to processes with `CAP_SYS_MODULE` [C2]. Certain: userfaultfd value `0` restricts unprivileged handling of kernel page faults through the syscall, but `/dev/userfaultfd` access is governed separately by device permissions [C7] [C8]. Workload-specific compatibility costs on AlmaLinux 10, Debian trixie, and Ubuntu 26.04 are unknown; test each platform rather than assuming equivalent behavior.

**Defaults and verification:** Retain the two existing defaults, with documented, approved exceptions for workloads that need the features. Keep the new userfaultfd setting opt-in until platform and benchmark checks are complete. On virtual machines for all three platforms, test the rendered configuration and effective `sysctl` values after application and reboot, workload operation, overrides, and unavailable keys. The existing io_uring verifier skips containers [C9]; container results alone are insufficient.

**Benchmark evidence:** As observed on 2026-12-19, CIS lists RHEL 10 benchmark 1.0.1 and Ubuntu 26.04 benchmark 1.0.0 [C10] [C11]. STIG Viewer lists RHEL 10 V1R3 dated 2026-09-17 [C12]. I could not verify the full benchmark text for the candidate settings or find a comparable-control adoption count. Therefore, the forecasts below are judgment, not calibrated rates.

## Forecast

All forecasts are for 2027-12-31. The CIS listings observed on 2026-12-19 and the STIG version history dated 2026-09-17 establish the editions to check, not adoption rates [C10] [C11] [C12]. None of the six outcomes was verified as already resolved.

- **F1: 30%. Guessing.** CIS RHEL 10 may add io_uring restriction, but workload compatibility can impede a general recommendation [C5].
- **F2: 15%. Guessing.** CIS RHEL 10 may add the TTY autoload restriction; no comparable adoption count was found.
- **F3: 30%. Guessing.** CIS Ubuntu 26.04 may add io_uring restriction, subject to the same compatibility concern [C5].
- **F4: 15%. Guessing.** CIS Ubuntu 26.04 may add the TTY restriction; no comparable adoption count was found.
- **F5: 15%. Guessing.** DISA may add the io_uring restriction, but the available revision history does not establish a sysctl adoption frequency [C12].
- **F6: 10%. Guessing.** DISA may add the TTY restriction; no comparable adoption count was found.

## Suggestion

For the 2027 release, retain the existing io_uring and TTY defaults, add explicit exception and effective-state tests, and introduce `vm.unprivileged_userfaultfd=0` only as an opt-in control. Before calling it beyond both benchmarks, search the full applicable, versioned CIS and DISA documents for the setting and equivalent requirements. Check `/dev/userfaultfd` permissions separately [C8].

## What Would Change This

A benchmark requirement already covering a candidate would change its classification and could resolve a forecast. Platform-specific application failures would justify an exception or a different default. A reproducible count of comparable controls added across benchmark revisions would warrant recalibrating the probabilities.
