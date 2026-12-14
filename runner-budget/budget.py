"""Size native macOS and Linux jobs without inspecting other jobs or credentials."""
import os
import re
import subprocess
import sys

GIB = 1024 ** 3


def positive(name, value):
    if not re.fullmatch(r"[1-9][0-9]{0,2}", value):
        raise ValueError(f"{name} must be an integer from 1 through 999")
    return int(value)


def memory_bytes():
    try:
        if sys.platform == "darwin":
            return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]))
        return os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, subprocess.CalledProcessError):
        return 0


def workers(cpus, memory, slots, allowance, maximum):
    # Reserve half the cores for subprocesses and the runner. Unknown capacity
    # admits a single worker so the job still runs.
    return max(1, min(cpus // (2 * slots), memory // (GIB * allowance * slots), maximum))


def main(env):
    slots = positive("slots", env.get("PULSE_RUNNER_SLOTS") or env["DEFAULT_SLOTS"])
    maximum = positive("maximum", env["MAX_WORKERS"])
    if env.get("PULSE_RUNNER_PARALLEL_MAX"):
        maximum = min(maximum, positive("runner ceiling", env["PULSE_RUNNER_PARALLEL_MAX"]))
    allowance = positive("gib-per-worker", env["GIB_PER_WORKER"])
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    memory = memory_bytes()
    count = workers(cpus or 1, memory, slots, allowance, maximum)
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(f"workers={count}", file=output)
    with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(f"Runner capacity — {cpus or 1} CPUs, {memory // GIB} GiB, "
              f"{slots} slots, {allowance} GiB per worker, **{count} workers**", file=summary)


if __name__ == "__main__":
    main(os.environ)
