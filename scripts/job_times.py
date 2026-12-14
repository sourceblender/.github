"""Summarize the jobs in one Actions run attempt, from paginated JSON on stdin."""
import datetime
import json
import sys


def instant(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def report(pages):
    if isinstance(pages, dict):
        pages = [pages]
    rows = []
    for page in pages:
        for job in page["jobs"]:
            if not job.get("runner_name") or not job.get("started_at") or not job.get("completed_at"):
                continue
            start = instant(job["started_at"])
            elapsed = (instant(job["completed_at"]) - start).total_seconds()
            delay = (start - instant(job["created_at"])).total_seconds() if job.get("created_at") else None
            rows.append((int(elapsed), int(delay) if delay is not None else None, job["name"]))
    return sorted(rows, key=lambda row: -row[0])


if __name__ == "__main__":
    rows = report(json.load(sys.stdin))
    print("runner_s\tbefore_start_s\tjob")
    for elapsed, delay, name in rows:
        print(elapsed, delay if delay is not None else "-", ascii(name), sep="\t")
    print(f"Combined runner seconds: {sum(row[0] for row in rows)}")
