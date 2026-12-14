"""The release App merges only its own version pull request, and only once CI passed there.

release_automerge.py runs from release-automerge.yml when a CI run completes. These drive
its decision against GitHub responses in the shapes the REST API returns, through a fake
that records every call, so each case shows exactly what was read and what was written.
"""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "release-automerge.yml"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release_automerge as tool  # noqa: E402

REPO = "sourceblender/example"
HEAD = "a" * 40
NEWER = "b" * 40
SLUG = "sourceblender-release"


def a_pull(**changes) -> dict:
    pull = {
        "number": 4131,
        "title": "chore(main): release 1.3.0",
        "draft": False,
        "user": {"login": f"{SLUG}[bot]", "type": "Bot"},
        "head": {
            "ref": tool.release_branch(REPO),
            "sha": HEAD,
            "repo": {"full_name": REPO},
        },
        "base": {"ref": "main"},
    }
    pull.update(changes)
    return pull


RELEASE_FILES = [
    {"filename": f, "status": "modified"} for f in sorted(tool.RELEASE_FILES)
]


class Fake(tool.Api):
    """Answers GETs from a table and records every call, reads and writes alike."""

    def __init__(self, answers: dict[str, tuple[int, object]], calls: list):
        self.answers = answers
        self.calls = calls

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        for pattern, answer in self.answers.items():
            if method + " " + path == pattern or re.fullmatch(
                pattern, method + " " + path
            ):
                return answer
        raise AssertionError(f"unexpected call {method} {path}")


def run(
    conclusion="success",
    pull=None,
    files=None,
    check=("success",),
    behind=0,
    write_status=200,
    **env,
):
    calls: list = []
    answers = {
        r"GET /repos/sourceblender/example/pulls\?.*": (
            200,
            [pull if pull is not None else a_pull()],
        ),
        r"GET /repos/sourceblender/example/pulls/4131/files\?per_page=100": (
            200,
            RELEASE_FILES if files is None else files,
        ),
        r"GET /repos/sourceblender/example/commits/[0-9a-f]{40}/check-runs\?check_name=check&filter=latest": (
            200,
            {"check_runs": [{"conclusion": c} for c in check]},
        ),
        r"GET /repos/sourceblender/example/compare/main\.\.\.[0-9a-f]{40}": (
            200,
            {"behind_by": behind},
        ),
        r"PUT /repos/sourceblender/example/pulls/4131/merge": (
            write_status,
            {"sha": "c" * 40}
            if write_status == 200
            else {"message": "Required approval"},
        ),
        r"PUT /repos/sourceblender/example/pulls/4131/update-branch": (
            202,
            {"message": "Updating"},
        ),
    }
    read, write = Fake(answers, calls), Fake(answers, calls)
    base = {
        "REPOSITORY": REPO,
        "APP_SLUG": SLUG,
        "RUN_EVENT": "pull_request",
        "RUN_CONCLUSION": conclusion,
        "RUN_HEAD_SHA": HEAD,
        "RUN_HEAD_BRANCH": tool.release_branch(REPO),
        "RUN_HEAD_REPO": REPO,
    }
    base.update(env)
    writes = []
    write.call = lambda method, path, body=None: (
        writes.append((method, path, body)),
        Fake.call(write, method, path, body),
    )[1]
    return tool.decide(base, read, write), calls, writes


class Merges(unittest.TestCase):
    def test_merges_the_tested_head_when_ci_and_check_passed(self):
        line, _, writes = run()
        self.assertEqual(line, f"merged #4131 at {HEAD[:9]} as {'c' * 9}")
        self.assertEqual(
            writes,
            [
                (
                    "PUT",
                    "/repos/sourceblender/example/pulls/4131/merge",
                    {
                        "sha": HEAD,
                        "merge_method": "squash",
                        "commit_title": "chore(main): release 1.3.0 (#4131)",
                    },
                )
            ],
        )

    def test_a_merge_github_refuses_stops_red(self):
        with self.assertRaisesRegex(tool.Refused, r"HTTP 405 \(Required approval\)"):
            run(write_status=405)

    def test_does_not_merge_when_check_has_not_passed_at_that_head(self):
        for check in ((), ("failure",), ("success", "failure"), (None,)):
            with self.subTest(check=check):
                line, _, writes = run(check=check)
                self.assertTrue(line.startswith("skip: check at"), line)
                self.assertEqual(writes, [])

    def test_does_not_merge_a_head_this_run_did_not_test(self):
        line, _, writes = run(
            pull=a_pull(
                head={
                    "ref": tool.release_branch(REPO),
                    "sha": NEWER,
                    "repo": {"full_name": REPO},
                }
            )
        )
        self.assertIn("has moved", line)
        self.assertEqual(writes, [])


class Refuses(unittest.TestCase):
    def test_component_is_derived_from_caller(self):
        for repo in ("example", "example-worker", "site"):
            self.assertEqual(
                tool.release_branch("sourceblender/" + repo),
                "release-please--branches--main--components--" + repo,
            )
        with self.assertRaises(tool.Refused):
            tool.release_branch("fork/example")
        self.assertEqual(
            run(RUN_HEAD_BRANCH=tool.release_branch("sourceblender/site"))[2], []
        )

    def test_rejects_wrong_title_app_partial_or_deleted_files(self):
        for kwargs in (
            {"pull": a_pull(title="fix: unrelated")},
            {"APP_SLUG": "another"},
            {"files": RELEASE_FILES[:1]},
            {"files": [RELEASE_FILES[0], dict(RELEASE_FILES[1], status="removed")]},
        ):
            with self.assertRaises(tool.Refused):
                run(**kwargs)

    def test_refuses_any_file_beyond_the_two_release_files(self):
        for files in (
            [*RELEASE_FILES, {"filename": "package.json"}],
            [{"filename": ".github/workflows/main.yml"}],
            [{"filename": "CHANGELOG.md", "previous_filename": "docs/x.md"}],
            [],
        ):
            with self.subTest(files=files), self.assertRaises(tool.Refused):
                run(files=files)

    def test_refuses_a_pull_request_not_opened_by_the_release_app(self):
        for user in (
            {"login": "maintainer", "type": "User"},
            {"login": "other[bot]", "type": "Bot"},
            {"login": f"{SLUG}[bot]", "type": "User"},
        ):
            with self.subTest(user=user), self.assertRaises(tool.Refused):
                run(pull=a_pull(user=user))

    def test_refuses_another_repository_branch_or_base(self):
        for pull in (
            a_pull(
                head={
                    "ref": tool.release_branch(REPO),
                    "sha": HEAD,
                    "repo": {"full_name": "fork/example"},
                }
            ),
            a_pull(head={"ref": "other", "sha": HEAD, "repo": {"full_name": REPO}}),
            a_pull(base={"ref": "develop"}),
        ):
            with self.subTest(pull=pull), self.assertRaises(tool.Refused):
                run(pull=pull)
        with self.assertRaises(tool.Refused):
            run(RUN_HEAD_REPO="fork/example")


class Updates(unittest.TestCase):
    def test_a_failed_run_behind_main_updates_the_branch_pinned_to_its_head(self):
        line, _, writes = run(conclusion="failure", behind=3)
        self.assertIn("updated #4131 from main", line)
        self.assertEqual(
            writes,
            [
                (
                    "PUT",
                    "/repos/sourceblender/example/pulls/4131/update-branch",
                    {"expected_head_sha": HEAD},
                )
            ],
        )

    def test_a_failed_run_on_current_main_is_left_for_a_person(self):
        line, _, writes = run(conclusion="failure", behind=0)
        self.assertIn("a person has to look", line)
        self.assertEqual(writes, [])


class Skips(unittest.TestCase):
    def test_other_runs_do_nothing(self):
        for env in (
            {"RUN_EVENT": "push"},
            {"RUN_HEAD_BRANCH": "topic/feature"},
            {"RUN_CONCLUSION": "cancelled"},
        ):
            with self.subTest(env=env):
                line, _, writes = run(**env)
                self.assertTrue(line.startswith("skip:"), line)
                self.assertEqual(writes, [])

    def test_a_draft_is_left_alone(self):
        line, _, writes = run(pull=a_pull(draft=True))
        self.assertIn("draft", line)
        self.assertEqual(writes, [])


class Workflow(unittest.TestCase):
    """The workflow passes what the tool reads, and runs the shared workflow code, not the PR's."""

    def setUp(self):
        self.text = WORKFLOW.read_text()

    def test_triggers_on_ci_completing_and_filters_to_the_release_branch(self):
        self.assertIn("github.event_name == 'workflow_run'", self.text)
        self.assertIn("workflow_call:", self.text)
        self.assertIn(
            "head_branch == format('release-please--branches--main--components--{0}', github.event.repository.name)",
            self.text,
        )
        self.assertIn("head_repository.full_name == github.repository", self.text)

    def test_never_checks_out_the_pull_request(self):
        checkout = self.text.split("actions/checkout@", 1)[1].split("- name:", 1)[0]
        self.assertIn("ref: ${{ fromJSON(toJSON(job)).workflow_sha }}", checkout)
        self.assertIn("repository: sourceblender/.github", checkout)
        self.assertEqual(self.text.count("actions/checkout@"), 1)
        self.assertIn("persist-credentials: false", checkout)

    def test_both_jobs_use_pinned_scripts_and_refuse_missing_workflow_identity(self):
        tag = (WORKFLOW.parent / "reserve-release-tag.yml").read_text()
        for flow in (self.text, tag):
            self.assertLess(
                flow.index('[[ "$SHARED_SHA"'), flow.index("actions/checkout@")
            )
            self.assertIn("ref: ${{ fromJSON(toJSON(job)).workflow_sha }}", flow)
            self.assertIn("repository: sourceblender/.github", flow)
        self.assertNotIn("RELEASE_APP_KEY", tag)
        self.assertIn("fetch-depth: 2", tag)
        self.assertIn("ref: ${{ github.sha }}", tag)
        self.assertIn("working-directory: source", tag)
        self.assertIn("python3 -I ../automation/scripts/reserve_release_tag.py", tag)

    def test_passes_every_variable_the_tool_reads(self):
        source = Path(tool.__file__).read_text()
        for name in sorted(
            set(re.findall(r'env(?:\.get\(|\[)["\']([A-Z_]+)["\']', source))
            - {"GITHUB_API_URL"}
        ):
            with self.subTest(name=name):
                self.assertIn(f"{name}:", self.text)

    def test_concurrency_is_on_the_filtered_job_not_the_workflow(self):
        before_jobs = self.text.split("\njobs:", 1)[0]
        self.assertNotIn("\nconcurrency:", before_jobs)
        job = self.text.split("\njobs:", 1)[1]
        self.assertLess(job.index("if: >-"), job.index("concurrency:"))
        self.assertIn("group: release-automerge", job)

    def test_the_app_token_can_only_write_contents_and_pull_requests(self):
        perms = re.findall(r"permission-([a-z-]+): (\w+)", self.text)
        self.assertEqual(
            sorted(perms), [("contents", "write"), ("pull-requests", "write")]
        )


if __name__ == "__main__":
    unittest.main()
