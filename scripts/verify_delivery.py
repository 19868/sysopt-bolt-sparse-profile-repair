#!/usr/bin/env python3
"""Offline entry point for the frozen SparseProfileRepair delivery."""
import argparse
import csv
import json
import os
from pathlib import Path
import random
import re
from statistics import median
import subprocess
import sys
import time

sys.path.insert(0, "real-baseline")
from ablation import COMMON, command, diagnostics, file_sha, write_json
from repair_mvp import LAYOUT, REPAIR, execute
from repair_v1_forensics import cfg, branch_evidence

BOLT = "/usr/local/bin/llvm-bolt"
FIXTURES = Path("fixtures")
VARIANTS = {"sparse": [], "fallthrough": ["--infer-fall-throughs"], "repair": [REPAIR]}


def regression(out):
    source = Path("tools/sparse-profile-repair.s")
    lines = [line.removeprefix("# RUN: ") for line in source.read_text().splitlines()
             if line.startswith("# RUN: ")]
    substitutions = {"%s": str(source), "%t": str(out / "regression"),
                     "%clang": "gcc", "%cflags": "",
                     "link_fdata ": "python3 tools/link_fdata.py ",
                     "llvm-objcopy ": "objcopy "}
    for key, value in substitutions.items():
        lines = [line.replace(key, value) for line in lines]
    command(["bash", "-euxo", "pipefail", "-c", "\n".join(lines)], log=out / "regression.log")
    print(f"PASS regression ({len(lines)} RUN directives)", flush=True)


def rewrite(original, profile, flags, output, log):
    argv = [BOLT, original, *COMMON, *LAYOUT, *flags]
    if profile is not None:
        argv.extend(["--data", profile])
    command([*argv, "-o", output], log=log)


def snapshot(src, profile, flags, log):
    stage = "after normalize CFG"
    args = [BOLT, src, "--data", profile, *COMMON, *LAYOUT, *flags,
            "--enable-bat", "--print-normalized", "-o", "/dev/null"]
    with log.open("w") as out, subprocess.Popen(
            [str(x) for x in args], stdout=subprocess.PIPE, text=True,
            errors="replace") as process:
        active = False
        for line in process.stdout:
            if line.startswith("Binary Function "):
                active = f" {stage} {{" in line
                if active:
                    line = line.replace(stage, "after building cfg", 1)
            if active:
                out.write(line)
            if line.startswith("End of Function "):
                active = False
        if process.wait():
            raise RuntimeError(f"BOLT CFG snapshot failed for {src}")
    return cfg(log)


def check_workload(name, out, repeats):
    source = FIXTURES / name
    original = FIXTURES / "bin" / f"{name}-O2"
    golden = json.loads((source / "expected.json").read_text())["test_sha256"]
    full = source / "full.fdata"
    sparse = source / "sparse.fdata"
    result = {"stdout_sha256": golden}
    for key, profile in (("full", full), ("no-profile", None)):
        off, on = out / (key + "-off"), out / (key + "-on")
        rewrite(original, profile, [], off, out / (key + "-off.log"))
        log = out / (key + "-on.log")
        rewrite(original, profile, [REPAIR], on, log)
        m = re.search(r"repaired_funcs=(\d+), repaired_edges=(\d+), repaired_blocks=(\d+), protected_split_blocks=(\d+)", log.read_text())
        assert m and all(int(n) == 0 for n in m.groups()), key
        assert file_sha(off) == file_sha(on), key
        digest = file_sha(on)
        for binary in (off, on):
            assert execute(name, binary, FIXTURES, source)[1] == golden
            binary.unlink()
        result[key] = {"pass": True, "elf_sha256": digest}
    binaries = {"original": original}
    for tag, flags in VARIANTS.items():
        binary = out / tag
        log = out / (tag + ".log")
        rewrite(original, sparse, flags, binary, log)
        binaries[tag] = binary
        result[tag] = diagnostics(log.read_text())["quality"]
    rng = random.Random("delivery-" + name)
    rounds = []
    with (out / "timing.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["round", "position", "variant", "elapsed_ns", "stdout_sha256"])
        for n in range(1, repeats + 1):
            order = list(binaries)
            rng.shuffle(order)
            row = {}
            for pos, tag in enumerate(order, 1):
                elapsed, observed = execute(name, binaries[tag], FIXTURES, source)
                assert observed == golden, (name, tag, n)
                row[tag] = elapsed
                writer.writerow([n, pos, tag, elapsed, observed])
            rounds.append(row)
    result["original"] = {"median_s": median(row["original"] for row in rounds) / 1e9}
    reference = snapshot(original, full, [], out / "full.cfg.log")
    baseline = snapshot(original, sparse, [], out / "sparse.cfg.log")
    candidates = {"sparse": baseline}
    for tag in ("fallthrough", "repair"):
        candidates[tag] = snapshot(original, sparse, VARIANTS[tag], out / (tag + ".cfg.log"))
    shared = set(reference) & set.intersection(*(set(c) for c in candidates.values()))
    for tag, candidate in candidates.items():
        rows = [row for a in shared for row in branch_evidence(reference[a], baseline[a], candidate[a])]
        result[tag].update(
            median_s=median(row[tag] for row in rounds) / 1e9,
            vs_sparse_pct=median(100 * (row[tag] / row["sparse"] - 1) for row in rounds),
            matched_functions=len(shared),
            wrong_direction=sum(r["excess"] > 0 and r["sparse_taken"] == 0 and
                                r["full_taken"] > r["full_fall"] for r in rows))
        binaries[tag].unlink()
    write_json(out / "metrics.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="use one timing round")
    parser.add_argument("--repeats", type=int, help="timing rounds per workload")
    parser.add_argument("--output", type=Path, default=Path("results"))
    args = parser.parse_args()
    repeats = args.repeats if args.repeats is not None else 1 if args.quick else 5
    if repeats < 1:
        parser.error("--repeats must be positive")
    allowed = os.sched_getaffinity(0)
    cpu = 1 if 1 in allowed else min(allowed)
    os.sched_setaffinity(0, {cpu})
    started = time.monotonic()
    args.output.mkdir(parents=True, exist_ok=True)
    print(f"LLVM {Path('BASELINE').read_text().strip()} | CPU {cpu} | {repeats} rounds", flush=True)
    print(f"llvm-bolt SHA256 {file_sha(Path(BOLT))}", flush=True)
    regression(args.output)
    results = {}
    for name in ("sqlite", "lua", "zstd"):
        print(f"Checking {name}...", flush=True)
        dest = args.output / name
        dest.mkdir(exist_ok=True)
        results[name] = check_workload(name, dest, repeats)
    print("workload variant       median(s)  vs sparse  CFG disc.  CFG gap  wrong-FT  functions")
    for name, result in results.items():
        print(f"{name:8} Full=PASS No-Profile=PASS stdout SHA256={result['stdout_sha256']}")
        print(f"{name:8} original      {result['original']['median_s']:9.4f}")
        for tag in VARIANTS:
            v = result[tag]
            print(f"{name:8} {tag:12} {v['median_s']:9.4f} {v['vs_sparse_pct']:+9.2f}% "
                  f"{v['cfg_discontinuity_pct']:9.2f}% {v['weighted_cfg_gap_pct']:7.2f}% "
                  f"{v['wrong_direction']:9} {v['matched_functions']:10}")
    elapsed = time.monotonic() - started
    write_json(args.output / "summary.json", {"cpu": cpu, "rounds": repeats,
               "elapsed_s": elapsed, "bolt_sha256": file_sha(Path(BOLT)), "workloads": results})
    print(f"PASS all checks in {elapsed:.2f}s | {args.output / 'summary.json'}")


if __name__ == "__main__":
    main()
