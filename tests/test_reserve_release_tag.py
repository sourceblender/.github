"""The fast path may create one immutable Git ref, never repair a conflicting one."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import reserve_release_tag as tool

SHA = "a" * 40
BEFORE = "b" * 40
REPO = "sourceblender/example"
TITLE = "chore(main): release 1.10.2"
TARGET = {"object": {"type": "commit", "sha": SHA}}
READ = ("GET", f"/repos/{REPO}/git/ref/tags/v1.10.2")


class Reserve(unittest.TestCase):
    def setUp(self):
        self.env = {
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_SHA": SHA,
            "BEFORE": BEFORE,
        }
        self.pr = {
            "merged": True,
            "title": TITLE,
            "merge_commit_sha": SHA,
            "changed_files": 2,
            "user": {"login": "sourceblender-release[bot]", "type": "Bot"},
            "head": {"ref": tool.release_branch(REPO), "repo": {"full_name": REPO}},
            "base": {"ref": "main", "repo": {"full_name": REPO}},
        }
        self.git = {
            "HEAD": SHA,
            "--format=%P": BEFORE,
            "--format=%s": TITLE + " (#4234)",
            "HEAD:.release-please-manifest.json": json.dumps({".": "1.10.2"}),
            "HEAD^:.release-please-manifest.json": json.dumps({".": "1.10.1"}),
        }
        self.files = "CHANGELOG.md\n.release-please-manifest.json"
        mock_git = patch.object(
            tool,
            "git",
            lambda *args: self.files if args[0] == "diff" else self.git[args[-1]],
        )
        mock_git.start()
        self.addCleanup(mock_git.stop)
        self.api = Mock()

    def run_with(self, *responses):
        self.api.call.side_effect = [(200, self.pr), *responses]
        return tool.reserve(self.env, self.api)

    def test_human_and_bot_merge(self):
        for actor in ("maintainer", "sourceblender-release[bot]"):
            self.pr["merged_by"] = {"login": actor}
            self.api.reset_mock()
            self.run_with((404, {}), (201, TARGET), (200, TARGET))
            self.assertEqual(
                [call.args for call in self.api.call.call_args_list],
                [
                    ("GET", f"/repos/{REPO}/pulls/4234"),
                    READ,
                    (
                        "POST",
                        f"/repos/{REPO}/git/refs",
                        {"ref": "refs/tags/v1.10.2", "sha": SHA},
                    ),
                    READ,
                ],
            )

    def test_existing_or_concurrently_created(self):
        self.run_with((200, TARGET))
        self.assertEqual(self.api.call.call_count, 2)
        self.run_with((404, {}), (422, {}), (200, TARGET))

    def test_collision_or_denial(self):
        wrong = (200, {"object": {"type": "commit", "sha": BEFORE}})
        for responses in [
            (wrong,),
            ((404, {}), (422, {}), wrong),
            ((404, {}), (403, {})),
            ((403, {}),),
        ]:
            with self.assertRaises(tool.Refused):
                self.run_with(*responses)

    def test_untrusted_pr(self):
        for obj, key, value in [
            (self.pr, "merge_commit_sha", BEFORE),
            (self.pr, "merged", False),
            (self.pr["user"], "login", "other"),
            (self.pr["head"], "ref", "topic"),
            (self.pr["head"]["repo"], "full_name", "other/example"),
        ]:
            with patch.dict(obj, {key: value}), self.assertRaises(tool.Refused):
                self.run_with()

    def test_bad_push(self):
        for obj, key, value in [
            (self.env, "BEFORE", SHA),
            (self.env, "GITHUB_REF", "refs/heads/topic"),
            (self.git, "--format=%s", "other (#4234)"),
            (self.git, "HEAD:.release-please-manifest.json", '{".":"1.10.1"}'),
        ]:
            with patch.dict(obj, {key: value}), self.assertRaises(tool.Refused):
                self.run_with()
        self.files += "\n.github/workflows/main.yml"
        with self.assertRaises(tool.Refused):
            self.run_with()
        self.api.call.assert_not_called()
