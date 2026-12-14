# Sourceblender community files

This repository holds Sourceblender's public organization profile and default
community files. GitHub displays these defaults for Sourceblender repositories
that do not provide their own file of the same type. A repository's own policy
takes precedence.

- [`profile/README.md`](profile/README.md) is the organization profile.
- `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, and `SUPPORT.md` are
  organization defaults.
- `.github/ISSUE_TEMPLATE/` and `.github/PULL_REQUEST_TEMPLATE.md` are
  default contribution templates.

These files contain no private operational configuration. A license for this
repository does not replace the license of any other repository: each project
must carry its own license when it is ready for public use and contribution.

## Runner capacity

Use `sourceblender/.github/runner-budget@<reviewed-full-commit-sha>` as a step
with an `id` of `budget` on native Linux or macOS runners with Python 3.9+.
Pass `${{ steps.budget.outputs.workers }}` as the test or build concurrency
limit (for example, `PYTEST_WORKERS`, `NX_PARALLEL`, or Go's `-p`). The step
sets no global language defaults and records the sizing decision in the job summary.

Inputs are positive integers up to 999. Set `slots` to the number of runner
services sharing the host (default 1), `gib-per-worker` to the estimated memory
cost (default 4) and `maximum` to the job ceiling (default 4). The action
divides half the CPUs and the memory budget between slots, admitting at least
one worker. Runner services can override slots with `PULSE_RUNNER_SLOTS`
and lower the ceiling with `PULSE_RUNNER_PARALLEL_MAX`. Use explicit limits
in containers where host memory can exceed the container allowance.

For a read-only timing report from this checkout, supply the repository and run ID.

```sh
gh api --paginate --slurp "repos/$REPO/actions/runs/$RUN_ID/jobs?per_page=100" | python3 scripts/job_times.py
```

The report sums completed jobs with assigned runners, including parallel work.
Time before start includes dependency waits and cannot establish queue pressure
alone. Compare equivalent workflows and attempts. Keep private run data local.
