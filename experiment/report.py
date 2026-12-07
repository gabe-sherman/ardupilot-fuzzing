#!/usr/bin/env python3
"""Command-line report for the fuzzing experiment.

  ./report.py                  print the per-trial and per-config table
  ./report.py --bugs-template  (re)write $EXP_ROOT/bugs.tsv from the CASR clusters
  ./report.py --selftest       check the parsing on a synthetic experiment

bugs.tsv has one row per CASR cluster. After reviewing a cluster's stack traces,
fill in bug_id (the same id for clusters that are the same root cause) and set
known_cve=yes for the repository's known CVE. Rows with an empty bug_id are
unreviewed and count toward no bug. Verdicts carry over by crash_line when the
template is regenerated, since cluster numbers can change.
"""
import csv
import json
import os
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

CONFIGS = ["stdin", "shmem", "persistent", "shmem_mut_v1", "shmem_mut_v2", "shmem_mut_v2_oracles"]
BUG_COLS = ["cluster", "bug_id", "known_cve", "reports", "configs", "crash_line", "note"]


def root():
    return Path(os.environ.get("EXP_ROOT", Path(os.environ.get("AP_FUZZ_ROOT", Path.home() / "apfuzz")) / "experiment"))


def read_stats(path):
    stats = {}
    if path.exists():
        for line in path.read_text().splitlines():
            k, _, v = line.partition(":")
            stats[k.strip()] = v.strip()
    return stats


def new_edges(plot_data):
    """edges_found in the last plot_data row minus the first (initial) sample."""
    if not plot_data.exists():
        return None
    lines = plot_data.read_text().splitlines()
    cols = [c.strip() for c in lines[0].lstrip("#").split(",")]
    rows = [[v.strip() for v in l.split(",")] for l in lines[1:] if l.strip()]
    if not rows:
        return None
    i = cols.index("edges_found")
    return int(rows[-1][i]) - int(rows[0][i])


def branch_cov(path):
    if not path.exists():
        return None
    b = json.loads(path.read_text())["data"][0]["totals"]["branches"]
    return b["covered"], b["count"]


def cluster_reports(base):
    """{cluster: [(config, trial, casrep path)]} from casr/clusters/clN."""
    out = {}
    cdir = base / "casr" / "clusters"
    if not cdir.is_dir():
        return out
    for cl in sorted(cdir.iterdir(), key=lambda p: (len(p.name), p.name)):
        reps = []
        for rep in cl.glob("*.casrep"):
            config, trial, _ = rep.name.split("__", 2)
            reps.append((config, trial, rep))
        if reps:
            out[cl.name] = reps
    return out


def crash_line(rep):
    try:
        return json.loads(rep.read_text()).get("CrashLine", "") or ""
    except (OSError, ValueError):
        return ""


def load_bugs(base):
    path = base / "bugs.tsv"
    if not path.exists():
        return []
    with path.open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


def write_bugs_template(base):
    old = {r["crash_line"]: r for r in load_bugs(base) if r.get("bug_id")}
    rows = []
    for cl, reps in cluster_reports(base).items():
        lines = sorted({crash_line(r) for _, _, r in reps} - {""})
        line = lines[0] if lines else ""
        prev = old.get(line, {})
        rows.append({
            "cluster": cl, "bug_id": prev.get("bug_id", ""), "known_cve": prev.get("known_cve", ""),
            "reports": len(reps), "configs": ",".join(sorted({c for c, _, _ in reps})),
            "crash_line": line, "note": prev.get("note", ""),
        })
    with (base / "bugs.tsv").open("w", newline="") as f:
        w = csv.DictWriter(f, BUG_COLS, delimiter="\t")
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {base / 'bugs.tsv'}: {len(rows)} clusters, "
          f"{sum(1 for r in rows if not r['bug_id'])} need review")


def collect(base):
    clusters = cluster_reports(base)
    verdict = {r["cluster"]: r for r in load_bugs(base)}
    trial_clusters = defaultdict(set)
    for cl, reps in clusters.items():
        for config, trial, _ in reps:
            trial_clusters[(config, trial)].add(cl)

    def bugs(cls, known):
        return {verdict[c]["bug_id"] for c in cls
                if c in verdict and verdict[c].get("bug_id")
                and (verdict[c].get("known_cve", "").lower() == "yes") == known}

    trials = []
    for tdir in sorted((base / "trials").glob("*/trial*")):
        config, trial = tdir.parent.name, tdir.name
        s = read_stats(tdir / "findings" / "default" / "fuzzer_stats")
        run_time = float(s.get("run_time", 0) or 0)
        cls = trial_clusters[(config, trial)]
        trials.append({
            "config": config, "trial": trial,
            "execs": float(s["execs_done"]) / run_time if run_time else None,
            "stability": float(s["stability"].rstrip("%")) if "stability" in s else None,
            "edges": new_edges(tdir / "findings" / "default" / "plot_data"),
            "branches": branch_cov(tdir / "coverage.json"),
            "crashes": int(s["saved_crashes"]) if "saved_crashes" in s else None,
            "clusters": cls, "bugs": bugs(cls, False), "known": bugs(cls, True),
        })
    unreviewed = [c for c in clusters if not verdict.get(c, {}).get("bug_id")]
    return trials, clusters, unreviewed


def fmt(v, spec):
    return "-" if v is None else format(v, spec)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def pct(b):
    return 100.0 * b[0] / b[1] if b and b[1] else None


def report(base):
    trials, clusters, unreviewed = collect(base)
    if not trials:
        sys.exit(f"no trials under {base / 'trials'}")
    hdr = f"{'config':<22} {'trial':<7} {'exec/s':>8} {'stab%':>6} {'new edges':>9} {'branch%':>8} " \
          f"{'crashes':>7} {'clusters':>8} {'bugs':>4} {'CVE':>3}"
    print(hdr)
    print("-" * len(hdr))
    order = {c: i for i, c in enumerate(CONFIGS)}
    by_config = defaultdict(list)
    for t in trials:
        by_config[t["config"]].append(t)
    all_bugs, all_known = set(), set()
    for config in sorted(by_config, key=lambda c: order.get(c, len(order))):
        ts = by_config[config]
        for t in ts:
            print(f"{config:<22} {t['trial']:<7} {fmt(t['execs'], '8.1f')} {fmt(t['stability'], '6.1f')} "
                  f"{fmt(t['edges'], '9d')} {fmt(pct(t['branches']), '8.2f')} {fmt(t['crashes'], '7d')} "
                  f"{len(t['clusters']):8d} {len(t['bugs']):4d} {len(t['known']):3d}")
        cls = set().union(*(t["clusters"] for t in ts))
        bugs = set().union(*(t["bugs"] for t in ts))
        known = set().union(*(t["known"] for t in ts))
        all_bugs |= bugs
        all_known |= known
        crashes = [t["crashes"] for t in ts if t["crashes"] is not None]
        print(f"{'':<22} {'mean':<7} {fmt(mean([t['execs'] for t in ts]), '8.1f')} "
              f"{fmt(mean([t['stability'] for t in ts]), '6.1f')} {fmt(mean([t['edges'] for t in ts]), '9.1f')} "
              f"{fmt(mean([pct(t['branches']) for t in ts]), '8.2f')} {fmt(mean(crashes), '7.1f')} "
              f"{mean([len(t['clusters']) for t in ts]):8.1f} {mean([len(t['bugs']) for t in ts]):4.1f} "
              f"{mean([len(t['known']) for t in ts]):3.1f}")
        print(f"{'':<22} {'all':<7} {'':>8} {'':>6} {'':>9} {'':>8} {sum(crashes):7d} "
              f"{len(cls):8d} {len(bugs):4d} {len(known):3d}")
        print()
    print("mean: average over a config's trials. all: total crashes, and clusters/bugs distinct across its trials.")
    print("bugs excludes the known CVE (CVE column).")
    print(f"\nCASR clusters (all trials): {len(clusters)}, unreviewed: {len(unreviewed)}"
          + (f" ({' '.join(unreviewed)}; fill in {base / 'bugs.tsv'})" if unreviewed else ""))
    print(f"Unique confirmed bugs, experiment-wide: {len(all_bugs)}"
          f"  (known CVE seen: {'yes' if all_known else 'no'})")


def selftest():
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        for config, trial, edges, crashes in [("shmem", "trial1", (100, 150), 2), ("persistent", "trial1", (100, 130), 1)]:
            f = base / "trials" / config / trial / "findings" / "default"
            f.mkdir(parents=True)
            (f / "fuzzer_stats").write_text(f"run_time          : 100\nexecs_done        : 5000\n"
                                            f"stability         : 97.50%\nsaved_crashes     : {crashes}\n")
            (f / "plot_data").write_text("# relative_time, edges_found\n" + f"60, {edges[0]}\n" + f"120, {edges[1]}\n")
            (f.parent.parent / "coverage.json").write_text(
                json.dumps({"data": [{"totals": {"branches": {"covered": 25, "count": 100}}}]}))
        for cl, names in {"cl1": ["shmem__trial1__a", "persistent__trial1__b"], "cl2": ["shmem__trial1__c"]}.items():
            (base / "casr" / "clusters" / cl).mkdir(parents=True)
            for n in names:
                (base / "casr" / "clusters" / cl / f"{n}.casrep").write_text(json.dumps({"CrashLine": f"x.cpp:{cl}"}))
        write_bugs_template(base)
        rows = load_bugs(base)
        rows[0]["bug_id"], rows[1]["bug_id"], rows[1]["known_cve"] = "B1", "CVE", "yes"
        with (base / "bugs.tsv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, BUG_COLS, delimiter="\t")
            w.writeheader()
            w.writerows(rows)
        write_bugs_template(base)  # verdicts must survive regeneration
        trials, clusters, unreviewed = collect(base)
        t = {x["config"]: x for x in trials}
        assert t["shmem"]["execs"] == 50.0 and t["shmem"]["edges"] == 50 and t["persistent"]["edges"] == 30
        assert t["shmem"]["stability"] == 97.5 and pct(t["shmem"]["branches"]) == 25.0
        assert t["shmem"]["bugs"] == {"B1"} and t["shmem"]["known"] == {"CVE"}
        assert t["persistent"]["bugs"] == {"B1"} and not t["persistent"]["known"]
        assert len(clusters) == 2 and not unreviewed
        report(base)
    print("selftest ok")


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--selftest":
        selftest()
    elif arg == "--bugs-template":
        write_bugs_template(root())
    else:
        report(root())
