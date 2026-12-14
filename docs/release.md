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
- A commit's image is never rebuilt under its own name once a version is published from it.
  Re-running a build, or changing build settings such as `zstd`, produces a new digest under
  the same `:sha-<commit>`. The published version still names the old digest, so resolve then
  refuses to deploy that version. That refusal is correct: cut a new version from a new commit
  rather than re-running the old build.
- A platform that builds from source (the LiveKit worker) calls resolve with `source-only: true`
  and no `images`: resolve still requires the published Release and its commit, and reads no
  image. Without `source-only`, an empty image list is refused, so forgetting `images` cannot
  turn a release source-only.
- Callers pin `@main` (and `shared-ref: main`) until these workflows have their own version;
  then both pin that version.

## Concurrent immutable builds and portable caching

`build-image.yml` keeps its existing defaults for callers: the Docker driver, local
builder cache, and `latest` on main. Repositories can opt into:

- `cache: true`: use the `docker-container` Buildx driver and import/export GitHub
  Actions layer cache with `scope` set to the image name. Each image has its own
  cache within the caller repository. This works on fresh hosted runners as well
  as compatible self-hosted runners; keep Buildx/BuildKit current on self-hosted
  hosts. No registry credentials are stored in the cache.
- `publish-latest: false`: push only `sha-<commit>`. This allows concurrent builds
  without a slower older run moving `latest` backwards. Pass the workflow's
  `digest` output to the platform deployment job, with the source commit, rather
  than resolving `latest` later.
- `runs-on: '"ubuntu-24.04"'`: use a GitHub-hosted Linux builder. The existing
  runner-label array/object inputs remain supported. Compare queue time and
  Docker build summaries before choosing runner capacity.

The portable layer cache does not export `RUN --mount=type=cache` contents. A
Dockerfile may still use these mounts on persistent builders, but a fresh runner
can have a warm layer cache and cold Go compiler/module mounts. If profiling
shows that matters, change the Dockerfile's dependency/build layers or provide a
persistent builder; do not introduce another cache transport by default.

Version publication must have one automatic owner. A repository orchestrating
publication with `needs` after successful commit-image builds should not also
publish independently on tag push. Keep manual dispatch for recovery. Existing
repositories using a tag-triggered publication workflow can keep that model when
they ensure the commit's images already exist before creating the tag.

### Publishing an exact qualified image set

Call `publish-version.yml` with `expected-digests` (JSON image name to SHA-256)
when publication must match an environment qualification receipt. The complete
image set is required. The publisher checks every source manifest and existing
version alias before writing any alias, then copies the frozen verified manifest
bytes. A changed source tag, missing component or digest mismatch fails before
publication. Existing callers omitting the input keep their current interface.

## Automatic single-component release PRs

Call `release-automerge.yml` on completion of the repository's PR checks.
Filter the caller to same-repository pull requests from the Release Please
branch for the repository name. Grant contents, pull requests and checks read.
Pass only the release App key as `RELEASE_APP_KEY` and configure the caller's
`RELEASE_APP_ID` variable. The App signs the squash merge so it triggers Main.
The App may bypass approval only through a pull request. Keep the required
GitHub Actions `check`, thread resolution, squash-only merges, linear history,
force-push and deletion protection in a separate ruleset with no bypass.

Call `reserve-release-tag.yml` on pushes to main that change the root
`.release-please-manifest.json`. Grant contents write and pull requests read.
It checks the merged PR and its single squash before creating a lightweight
version tag. A conflicting ref stops the job. The tag is reserved promptly
because a subsequent workflow edit may prevent tagging the earlier commit.

Pin both calls to the same reviewed full commit SHA and pass a JSON runner
selector as `runs-on`. Both jobs use their own workflow revision for scripts.
The release branch must end in the repository name, the title must be
`chore(main): release X.Y.Z`, and only the manifest and changelog may change.
Keep Release Please, Dev readback, publication and production promotion in the
caller. A Git tag alone cannot qualify an artifact for deployment.
