"""Run all random testers side by side, one on each processor.

A failing tester prints the program and its seed. Every run with the same seed
starts with the same programs. Run:
python3 -B tests/fuzz.py --seconds 60 --seed 1
"""
import argparse
import concurrent.futures
import os
from pathlib import Path
import subprocess
import sys

NAMES = ["update", "path", "data", "map", "arithmetic", "json", "enum", "names", "expression", "pattern", "store", "result", "number", "text", "math", "decimal", "parts", "program", "buffer", "flow", "memory", "rows", "bounds", "function"]


def run(name, seconds, seed):
    script = Path(__file__).with_name(name + "_fuzz.py")
    done = subprocess.run([sys.executable, "-B", script, "--seconds", str(seconds), "--seed", str(seed)],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=seconds + 300)
    return name, seed, done.returncode, done.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    # Every processor gets work, and every tester at least one.
    count = max(len(NAMES), os.cpu_count() or 1)
    failed = []
    with concurrent.futures.ThreadPoolExecutor(count) as pool:
        jobs = [pool.submit(run, NAMES[i % len(NAMES)], args.seconds, 1000 * args.seed + i) for i in range(count)]
        for job in concurrent.futures.as_completed(jobs):
            name, seed, status, output = job.result()
            lines = output.strip().split("\n")
            print(f"{name} seed {seed}: " + (lines[-1] if status == 0 else f"exit {status}\n" + "\n".join(lines[-40:])), flush=True)
            if status:
                failed.append(f"{name} seed {seed}")
    # The last line names all of them, whatever stands above it.
    print("failed: " + ", ".join(failed) if failed else "all testers passed")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
