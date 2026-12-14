#!/usr/bin/env python3
"""Merge the release App's own version pull request once its CI passes, and nothing else.

The reusable workflow runs its own pinned scripts without checking out the PR.
    RUN_EVENT, RUN_CONCLUSION, RUN_HEAD_SHA, RUN_HEAD_BRANCH, RUN_HEAD_REPO
    REPOSITORY, APP_SLUG, GITHUB_API_URL
    READ_TOKEN: the run's own GITHUB_TOKEN, for every read (pull, files, compare, check runs)
    GH_TOKEN: the release App's installation token, used only for the merge or branch update

What it does, and nothing more:

- **Success:** the PR is the App's own, from this repository's release branch into main,
  changing only the two release files, at exactly the head this CI run tested, and the
  required `check` passed there. Then it squash-merges that head (`sha` pins it, so a
  newer push makes GitHub refuse).
- **Failure while behind main:** it asks GitHub to update the branch from main, pinned to
  the head it read, so CI runs again on current main. It does not merge.
- **Anything else:** a newer head, a run that was not a release run, or a cancelled run.
  It does nothing and says why.

Anything that is not what this was written to merge stops the job red (exit 1): a different
author, branch, base, repository or file list.

GitHub still enforces CI itself. The App bypasses only the approval ruleset. Required
status checks, linear history and no force-push stay in a ruleset nobody bypasses.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request


def release_branch(repo: str) -> str:
    if not re.fullmatch(r"sourceblender/[A-Za-z0-9_.-]+", repo):
        raise Refused("expected a Source Blender repository")
    return "release-please--branches--main--components--" + repo.split("/")[1]


BASE = "main"
RELEASE_FILES = frozenset({".release-please-manifest.json", "CHANGELOG.md"})
REQUIRED_CHECK = "check"


class Refused(Exception):
    """The pull request is not one this was written to merge. Nothing is changed."""


class Api:
    """The few GitHub REST calls this needs, with the release App's token."""

    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def call(
        self, method: str, path: str, body: dict | None = None
    ) -> tuple[int, object]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
                return response.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw) if raw else None
            except ValueError:
                return error.code, None


def ok(status: int, payload: object, what: str) -> object:
    if status // 100 != 2:
        message = payload.get("message") if isinstance(payload, dict) else None
        raise Refused(
            f"{what}: HTTP {status}"
            + (f" ({message})" if isinstance(message, str) else "")
        )
    return payload


def decide(env: dict[str, str], api: Api, write: Api) -> str:
    """Act on one finished CI run, and return the one line that says what was done."""
    repo = env["REPOSITORY"]
    branch = release_branch(repo)
    if env.get("RUN_EVENT") != "pull_request" or env.get("RUN_HEAD_BRANCH") != branch:
        return "skip: not a CI run of the release branch"
    if env.get("RUN_HEAD_REPO") != repo:
        raise Refused(
            f"the release branch run came from {env.get('RUN_HEAD_REPO')!r}, not {repo!r}"
        )

    owner = repo.split("/", 1)[0]
    query = urllib.parse.urlencode(
        {"state": "open", "base": BASE, "head": f"{owner}:{branch}"}
    )
    pulls = ok(
        *api.call("GET", f"/repos/{repo}/pulls?{query}"),
        "listing release pull requests",
    )
    if not isinstance(pulls, list) or not pulls:
        return "skip: no open release pull request"
    if len(pulls) != 1:
        raise Refused(f"{len(pulls)} open pull requests from {branch}; expected one")
    pull = pulls[0]
    number = pull["number"]

    author = pull.get("user") or {}
    if env["APP_SLUG"] != "sourceblender-release":
        raise Refused("unexpected release App")
    if not re.fullmatch(
        r"chore\(main\): release (?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}",
        pull.get("title", ""),
    ):
        raise Refused("expected a stable release title")
    if author.get("type") != "Bot" or author.get("login") != f"{env['APP_SLUG']}[bot]":
        raise Refused(f"#{number} is by {author.get('login')!r}, not the release App")
    if (pull.get("head") or {}).get("repo", {}).get("full_name") != repo or pull[
        "head"
    ].get("ref") != branch:
        raise Refused(f"#{number} does not come from {repo}:{branch}")
    if (pull.get("base") or {}).get("ref") != BASE:
        raise Refused(f"#{number} does not target {BASE}")
    if pull.get("draft"):
        return f"skip: #{number} is a draft"

    head = pull["head"]["sha"]
    if head != env.get("RUN_HEAD_SHA"):
        return f"skip: #{number} has moved to {head[:9]} since this run tested {env.get('RUN_HEAD_SHA', '')[:9]}"

    files = ok(
        *api.call("GET", f"/repos/{repo}/pulls/{number}/files?per_page=100"),
        f"listing #{number}'s files",
    )
    names = {item["filename"] for item in files} if isinstance(files, list) else set()
    if (
        names != RELEASE_FILES
        or len(files) != len(RELEASE_FILES)
        or any(
            item.get("previous_filename") or item.get("status") != "modified"
            for item in files
        )
    ):
        raise Refused(
            f"#{number} changes {sorted(names)}; only {sorted(RELEASE_FILES)} may be merged automatically"
        )

    conclusion = env.get("RUN_CONCLUSION")
    if conclusion == "success":
        runs = ok(
            *api.call(
                "GET",
                f"/repos/{repo}/commits/{head}/check-runs?check_name={REQUIRED_CHECK}&filter=latest",
            ),
            f"reading {REQUIRED_CHECK} at {head[:9]}",
        )
        results = [run.get("conclusion") for run in (runs or {}).get("check_runs", [])]
        if not results or any(result != "success" for result in results):
            return f"skip: {REQUIRED_CHECK} at {head[:9]} reads {results or 'nothing'}, not success"
        status, payload = write.call(
            "PUT",
            f"/repos/{repo}/pulls/{number}/merge",
            {
                "sha": head,
                "merge_method": "squash",
                "commit_title": f"{pull['title']} (#{number})",
            },
        )
        merged = ok(status, payload, f"merging #{number} at {head[:9]}")
        return f"merged #{number} at {head[:9]} as {str((merged or {}).get('sha', ''))[:9]}"

    if conclusion == "failure":
        compare = ok(
            *api.call("GET", f"/repos/{repo}/compare/{BASE}...{head}"),
            f"comparing #{number} with {BASE}",
        )
        behind = (compare or {}).get("behind_by", 0)
        if not behind:
            return f"skip: #{number} failed CI at {head[:9]} and is not behind {BASE}; a person has to look"
        ok(
            *write.call(
                "PUT",
                f"/repos/{repo}/pulls/{number}/update-branch",
                {"expected_head_sha": head},
            ),
            f"updating #{number} from {BASE}",
        )
        return f"updated #{number} from {BASE} ({behind} commits behind at {head[:9]}); CI runs again"

    return f"skip: CI concluded {conclusion!r}"


def main() -> int:
    env = dict(os.environ)
    try:
        url = env.get("GITHUB_API_URL", "https://api.github.com")
        print(decide(env, Api(url, env["READ_TOKEN"]), Api(url, env["GH_TOKEN"])))
        return 0
    except Refused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
