# Harness comparison experiment

Compares six AFL++ setups for ArduCopter's MAVLink handling: which ones run
faster, which reach more code, and which find more failures.

| Config | Binary | Mutator |
|---|---|---|
| `stdin` | `fuzz/variants/fuzz_handle_message_stdin.cpp` (original harness from git `b64c18e`, input on stdin) | - |
| `shmem` | `fuzz/variants/fuzz_handle_message_shmem.cpp` | - |
| `persistent` | `fuzz/variants/fuzz_handle_message_persistent.cpp` | - |
| `shmem_mut_v1` | shmem | `fuzz/variants/mavlink_mutator_v1.c` |
| `shmem_mut_v2` | shmem | `fuzz/mutator/mavlink_mutator.c` |
| `shmem_mut_v2_oracles` | `fuzz/harness` (shmem + vehicle-state checks) | v2 |

Persistent mode is something we explored but pivoted away from because of
low stability. The persistent harness runs up to 100 inputs in one forked
child (`__AFL_LOOP(100)`) and resets nothing between them. Armed state,
flight mode, missions, fences, parameters, half-finished protocol sessions
and the simulated clock all carry into the next input. The same input can
then take different paths, and a crash may not reproduce from its file alone.
The mutators and state checks are therefore evaluated on the fork-per-input
shmem harness. `persistent` stays in the experiment to show the throughput
it buys and the stability it costs.

Every trial uses the same ArduPilot commit, build settings, seed corpus
(`fuzz/corpus`), dictionary, timeout and one pinned CPU core. RNG seeds are
not fixed.

## Running it

```sh
./experiment/build.sh        # all binaries + mutators + coverage build -> ~/apfuzz/experiment/bin
./experiment/run_trials.sh   # 6 configs x 2 trials x 6 h, 6 at a time (about 12 h wall time)
./experiment/coverage.sh     # replay each final queue through the LLVM coverage build
./experiment/triage.sh       # CASR reports, pooled and clustered; writes bugs.tsv
#   review the clusters, fill in bug_id / known_cve in ~/apfuzz/experiment/bugs.tsv
./experiment/report.py       # the table
```

Settings: `HOURS`, `TRIALS`, `PARALLEL` (trials at once, one CPU each),
`FIRST_CPU`, `TIMEOUT` (ms) and `EXP_ROOT` (default `~/apfuzz/experiment`).
`run_trials.sh shmem persistent` runs only those configs. A trial whose
directory already exists is skipped, never resumed. Delete the directory to
rerun it. Each trial writes `trials/<config>/trialN/{meta,afl.log,findings,work}`.
`meta` records the binary hash, mutator, CPU and start/end times.

`build.sh` reuses `~/apfuzz/ardupilot` for the four fuzzing binaries (only the
harness file is recompiled for each one). The coverage build needs its own
checkout at `~/apfuzz/ardupilot-cov`, since it uses plain clang, so the first
run does one more full ArduPilot build. `triage.sh` needs CASR
(`cargo install casr`).

## What the report shows

- **exec/s**: `execs_done / run_time` from `fuzzer_stats`.
- **stab%**: AFL++ stability. Watch this for `persistent`, which carries
  vehicle state from one input to the next.
- **new edges**: last `edges_found` minus the first sample in `plot_data`.
- **branch%**: LLVM branch coverage of the final queue, from one shared
  coverage build. The build boots the vehicle once and forks a child per
  input, so every input starts from the same warmed-up state. Branches that
  only show up when state carries across persistent iterations are missed.
- **crashes**: `saved_crashes`.
- **clusters**: CASR stack-trace clusters across the whole pool that contain a
  report from that trial or config.
- **bugs / CVE**: distinct `bug_id`s from `bugs.tsv` among those clusters. The
  known CVE (`known_cve=yes`) is counted on its own, not in `bugs`.

Bug credit works like this. When several configs hit the same bug, each of
them gets credit, and the experiment-wide total counts that bug once. A
cluster with an empty `bug_id` is unreviewed and counts as no bug. Give two
clusters the same `bug_id` when review shows one root cause. If you rerun
`triage.sh`, the template is regenerated and existing verdicts carry over,
matched by crash line.
