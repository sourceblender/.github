# Releasing a Source Blender service

One system for every repo (pulse, pulse-tasks, pulse-gpt-live-worker, pulse-tools).
Contract and decisions: sourceblender/pulse#3646.

## The three moments

1. **Merge to main** → `build-image.yml` builds the image and pushes `:sha-<commit>` and `:latest`.
   Dev follows `:latest`.
2. **Cut a version**: create the Git tag on a tested commit (`vX.Y.Z`, or `<service>-vX.Y.Z` in
   pulse-tools; GitHub UI or `git tag` + push). The repo's tag workflow calls
   `publish-version.yml`, which copies each image's commit manifest to `:vX.Y.Z` (no rebuild),
   checks the digest did not move, and publishes the GitHub Release.
3. **Deploy a version**: run the repo's **Deploy version** workflow with `version`. It is always
   `resolve-version.yml` → the repo's own platform job → `report-version.yml`.
   No commit or digest is typed, and dev does not have to be up (hotfixes).
   Rolling back is deploying the earlier version.

## A repo's platform job

The only per-repo code. It receives `version`, `commit` and `digests` from resolve, deploys
through its platform (Coolify for Pulse, Tasks and tools; LiveKit for the worker), and outputs:

- `deploy_id`: the platform's own deployment id where it has one (a Coolify application
  deployment uuid, a LiveKit version id). A Coolify **service** restart has no deployment
  uuid, so Tasks passes the GitHub Actions run id instead, and its step summary carries the
  service uuid, the running image id and the start time. The report's deploy id column holds
  either kind; the repo's platform job says which;
- `running`: JSON, image or service → what is running, **read from the platform's own record**
  (the running container's image digest, Coolify's deployment record, LiveKit's version), never
  copied from the inputs. A readback that echoes its input can never fail, so it is not a check;
- `health`: `healthy`, or the platform's word for what it saw.

`report-version.yml` fails if any running value differs from the released digest or commit, or
health is not `healthy`.

## Rules

- Publish, resolve and report are `uses:` of these shared workflows in every repo, never copies.
- A version name is never moved to a different digest; cut a new version instead.
- Callers pin one released commit of this repo in both places: `uses: …@<commit> # vX.Y.Z`
  and `shared-ref: <commit> # vX.Y.Z`, so the workflow and the `release.py` it runs come from
  the same commit. `shared-ref` is required and must be a full 40-character commit (v1.1.0);
  a caller that leaves it out fails instead of quietly running main. Upgrade both lines
  together, in a reviewed PR.
- A platform that builds from source (the LiveKit worker) passes no `images` to resolve: the
  release is source-only, and resolve still requires the published Release and its commit.
