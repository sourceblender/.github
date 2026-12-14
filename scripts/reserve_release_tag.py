"""Reserve the version ref on the release squash, regardless of who merged it."""

import json
import os
import re
import subprocess
import sys

from pathlib import Path

# Isolated Python excludes the working directory and PYTHONPATH.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_automerge import BASE, RELEASE_FILES, Api, Refused, ok, release_branch

MANIFEST = ".release-please-manifest.json"
NUMBER = r"(?:0|[1-9][0-9]*)"


def git(*args):
    return subprocess.check_output(["git", *args], text=True).rstrip("\n")


def version(revision):
    data = json.loads(git("show", f"{revision}:{MANIFEST}"))
    if (
        not isinstance(data, dict)
        or set(data) != {"."}
        or not re.fullmatch(rf"{NUMBER}\.{NUMBER}\.{NUMBER}", str(data["."]))
    ):
        raise Refused("expected a single stable version")
    return data["."]


def reserve(env, api):
    repo = env["GITHUB_REPOSITORY"]
    sha = env["GITHUB_SHA"]
    if (
        env["GITHUB_EVENT_NAME"] != "push"
        or env["GITHUB_REF"] != f"refs/heads/{BASE}"
        or not re.fullmatch("[0-9a-f]{40}", sha)
        or git("rev-parse", "HEAD") != sha
        or git("log", "-1", "--format=%P") != env["BEFORE"]
    ):
        raise Refused("expected a single squash pushed to main")
    files = git("diff", "--no-renames", "--name-only", "HEAD^", "HEAD").splitlines()
    if set(files) != RELEASE_FILES:
        raise Refused("expected only the release manifest and changelog")
    new = version("HEAD")
    if tuple(map(int, new.split("."))) <= tuple(map(int, version("HEAD^").split("."))):
        raise Refused("version did not increase")
    title = f"chore(main): release {new}"
    match = re.fullmatch(
        re.escape(title) + r" \(#([1-9][0-9]*)\)", git("log", "-1", "--format=%s")
    )
    if not match:
        raise Refused("release subject does not match manifest")

    root = f"/repos/{repo}"
    pr = ok(*api.call("GET", f"{root}/pulls/{match[1]}"), "reading release PR")
    if (
        not pr["merged"]
        or pr["merge_commit_sha"] != sha
        or pr["title"] != title
        or pr["user"]["login"] != "sourceblender-release[bot]"
        or pr["user"]["type"] != "Bot"
        or pr["head"]["ref"] != release_branch(repo)
        or pr["base"]["ref"] != BASE
        or any(pr[side]["repo"]["full_name"] != repo for side in ("head", "base"))
        or pr["changed_files"] != len(RELEASE_FILES)
    ):
        raise Refused("not the release App's merged version PR")

    ref = f"tags/v{new}"
    path = f"{root}/git/ref/{ref}"
    status, result = api.call("GET", path)
    if status == 404:
        # Release Please may have won the race. Never update or delete a ref.
        status, result = api.call(
            "POST", f"{root}/git/refs", {"ref": f"refs/{ref}", "sha": sha}
        )
        if status != 422:
            ok(
                status,
                result,
                f"creating {ref} at {sha}, check workflow permissions if denied",
            )
        status, result = api.call("GET", path)
    target = ok(status, result, f"verifying {ref}")["object"]
    if target["type"] != "commit" or target["sha"] != sha:
        raise Refused(f"{ref} does not point directly to {sha}")
    return f"Verified {ref} at {sha}"


if __name__ == "__main__":
    try:
        print(
            reserve(
                os.environ, Api(os.environ["GITHUB_API_URL"], os.environ["GH_TOKEN"])
            )
        )
    except Refused as error:
        sys.exit(str(error))
