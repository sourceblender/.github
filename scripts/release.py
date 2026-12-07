#!/usr/bin/env python3
"""Shared release steps for every Source Blender repo: publish, resolve, report.

publish  copy each image's source manifest to :vX.Y.Z (literal bytes, no rebuild), verify digests
resolve  a published release -> its commit and each image's :vX.Y.Z digest
report   one summary table; fail if anything running differs from what was released

Reads GITHUB_TOKEN, GITHUB_REPOSITORY, GITHUB_API_URL, GITHUB_ACTOR. Prints no secret.
Writes outputs to GITHUB_OUTPUT and the table to GITHUB_STEP_SUMMARY.
"""
import base64, hashlib, json, os, re, sys, urllib.error, urllib.request

OWNER = 'sourceblender'
TAG = re.compile(r'^(?:(?P<service>[a-z0-9][a-z0-9-]*)-)?(?P<version>v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*))$')
ACCEPT = ', '.join([
    'application/vnd.oci.image.index.v1+json',
    'application/vnd.docker.distribution.manifest.list.v2+json',
    'application/vnd.oci.image.manifest.v1+json',
    'application/vnd.docker.distribution.manifest.v2+json',
])


SOURCE_ONLY_NOTE = 'Source-only release: no image; the platform deploys this commit.'


class Stop(Exception):
    pass


def http(url, headers, method='GET', data=None):
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, dict(res.headers), res.read()
    except urllib.error.HTTPError as err:
        return err.code, dict(err.headers), b''


def env(name):
    value = os.environ.get(name, '')
    if not value:
        raise Stop(f'{name} is not set')
    return value


def gh(path):
    status, _, body = http(f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{env('GITHUB_REPOSITORY')}/{path}",
                           {'Authorization': 'Bearer ' + env('GITHUB_TOKEN'), 'Accept': 'application/vnd.github+json'})
    return status, (json.loads(body) if body else None)


def parse_tag(tag):
    m = TAG.fullmatch(tag)
    if not m:
        raise Stop(f'{tag!r} is not vX.Y.Z or <service>-vX.Y.Z')
    return m['version']


def tag_commit(tag):
    status, body = gh(f'commits/tags%2F{tag}')
    if status != 200 or not re.fullmatch(r'[0-9a-f]{40}', (body or {}).get('sha', '')):
        raise Stop(f'tag {tag} does not resolve to a commit ({status})')
    return body['sha']


def registry_token(image, scope):
    basic = base64.b64encode(f"{env('GITHUB_ACTOR')}:{env('GITHUB_TOKEN')}".encode()).decode()
    status, _, body = http(f'https://ghcr.io/token?service=ghcr.io&scope=repository:{OWNER}/{image}:{scope}',
                           {'Authorization': 'Basic ' + basic})
    token = json.loads(body).get('token') if status == 200 and body else None
    if not token:
        raise Stop(f'registry refused {scope} on {image} ({status}); the package may need this repo granted Actions access')
    return token


def manifest(image, ref, token):
    status, headers, body = http(f'https://ghcr.io/v2/{OWNER}/{image}/manifests/{ref}',
                                 {'Authorization': 'Bearer ' + token, 'Accept': ACCEPT})
    if status == 404:
        return None, None, None
    if status != 200:
        raise Stop(f'{image}:{ref} read failed ({status})')
    digest = 'sha256:' + hashlib.sha256(body).hexdigest()
    header = {k.lower(): v for k, v in headers.items()}
    if header.get('docker-content-digest') not in (None, digest):
        raise Stop(f'{image}:{ref} digest header disagrees with its bytes')
    return digest, header.get('content-type'), body


def images_arg(raw, source_only=False):
    images = [line.strip() for line in raw.splitlines() if line.strip()]
    for image in images:
        if not re.fullmatch(r'[a-z0-9][a-z0-9._-]*', image):
            raise Stop(f'bad image name {image!r}')
    if source_only and images:
        raise Stop('a source-only release names no images')
    if not images and not source_only:
        raise Stop('no images given')
    return images


def source_only_arg(raw):
    if raw not in ('', 'true', 'false'):
        raise Stop(f'source-only must be true or false, got {raw!r}')
    return raw == 'true'


def output(**values):
    with open(env('GITHUB_OUTPUT'), 'a') as fh:
        for key, value in values.items():
            fh.write(f'{key}={value}\n')


def summary(text):
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a') as fh:
            fh.write(text + '\n')
    print(text)


def publish(tag, images, source_tag, expected_digests=""):
    version, commit = parse_tag(tag), tag_commit(tag)
    source = source_tag.replace('{commit}', commit)
    expected = None
    if expected_digests:
        try:
            expected = json.loads(expected_digests)
        except (TypeError, ValueError):
            raise Stop('expected digests must be a complete image-to-SHA256 map')
        if not isinstance(expected, dict) or set(expected) != set(images) or any(
                not isinstance(digest, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', digest)
                for digest in expected.values()):
            raise Stop('expected digests must be a complete image-to-SHA256 map')
    digests, plans = {}, []
    for image in images:
        token = registry_token(image, 'pull,push')
        digest, ctype, body = manifest(image, source, token)
        if digest is None:
            raise Stop(f'{image}:{source} does not exist; build it before publishing {tag}')
        if expected is not None and digest != expected[image]:
            raise Stop(f'{image}: source manifest differs from the qualified digest; refusing publication')
        existing, _, _ = manifest(image, version, token)
        if existing not in (None, digest):
            raise Stop(f'{image}:{version} already names {existing}, not {digest}; choose a new version')
        plans.append((image, token, digest, ctype, body, existing))
    # Freeze every verified source manifest before writing any version alias.
    # A moving source tag cannot swap the bytes after qualification/preflight.
    for image, token, digest, ctype, body, existing in plans:
        if existing is None:
            status, _, _ = http(f'https://ghcr.io/v2/{OWNER}/{image}/manifests/{version}',
                                {'Authorization': 'Bearer ' + token, 'Content-Type': ctype}, 'PUT', body)
            if status not in (200, 201):
                raise Stop(f'{image}:{version} write failed ({status})')
        after, _, _ = manifest(image, version, token)
        if after != digest:
            raise Stop(f'{image}:{version} resolves to {after}, expected {digest}')
        digests[image] = digest
    status, release = gh(f'releases/tags/{tag}')
    if status not in (200, 404):
        raise Stop(f'release {tag} lookup failed ({status})')
    if status == 404:
        notes = f'Commit: {commit}\n\n' + ('\n'.join(f'- `{i}:{version}` → `{d}`' for i, d in digests.items()) or SOURCE_ONLY_NOTE)
        req_status, _, _ = http(f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{env('GITHUB_REPOSITORY')}/releases",
                                {'Authorization': 'Bearer ' + env('GITHUB_TOKEN'), 'Accept': 'application/vnd.github+json'},
                                'POST', json.dumps({'tag_name': tag, 'name': tag, 'body': notes}).encode())
        if req_status != 201:
            raise Stop(f'release {tag} could not be created ({req_status})')
        status, release = gh(f'releases/tags/{tag}')
    if status != 200 or not release or release.get('draft') or release.get('prerelease'):
        raise Stop(f'release {tag} is not published (draft or prerelease, or unreadable: {status})')
    output(version=version, commit=commit, digests=json.dumps(digests, separators=(',', ':')))
    summary(f'### Published {tag}\n\nCommit `{commit}`\n\n' + ('\n'.join(f'- `{i}:{version}` → `{d}`' for i, d in digests.items()) or SOURCE_ONLY_NOTE))


def resolve(tag, images, source_tag='sha-{commit}'):
    version = parse_tag(tag)
    status, release = gh(f'releases/tags/{tag}')
    if status != 200 or release.get('draft') or release.get('prerelease'):
        raise Stop(f'{tag} is not a published release')
    commit = tag_commit(tag)
    source = source_tag.replace('{commit}', commit)
    digests = {}
    for image in images:
        token = registry_token(image, 'pull')
        digest, _, _ = manifest(image, version, token)
        if digest is None:
            raise Stop(f'{image}:{version} does not exist; publish {tag} first')
        built, _, _ = manifest(image, source, token)
        if built != digest:
            raise Stop(f'{image}:{version} is {digest} but the tagged commit\'s image {image}:{source} is {built}; refusing to deploy')
        digests[image] = digest
    output(version=version, commit=commit, digests=json.dumps(digests, separators=(',', ':')))
    body = '\n'.join(f'- `{i}:{version}` → `{d}`' for i, d in digests.items()) or SOURCE_ONLY_NOTE
    summary(f'### Resolved {tag}\n\nCommit `{commit}`\n\n' + body)


def report(version, commit, digests, deploy_id, running, health):
    expected = json.loads(digests or '{}')
    actual = json.loads(running or '{}')
    if not actual:
        raise Stop('nothing to report: the platform job reported no running image or service')
    if not deploy_id:
        raise Stop('no deploy id: the platform job must report its deployment')
    if not re.fullmatch(r'[0-9a-f]{40}', commit or ''):
        raise Stop('commit must be a full 40-character commit')
    rows, bad = [], []
    for name in sorted(set(expected) | set(actual)):
        want = expected.get(name, commit)
        got = actual.get(name, '')
        ok = bool(got) and (got == want or got == commit)
        rows.append(f'| {version} | `{commit[:12]}` | {name} | `{want}` | `{got or "not reported"}` | {"yes" if ok else "NO"} | {deploy_id or "none"} | {health or "unknown"} |')
        if not ok:
            bad.append(name)
    summary('### Deploy version readback\n\n| version | commit | image or service | expected | running | match | deploy id | health |\n'
            '|---|---|---|---|---|---|---|---|\n' + '\n'.join(rows))
    if bad or health != 'healthy':
        raise Stop(f'readback failed: mismatched {bad or "none"}, health {health or "unknown"}')


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ''
    e = os.environ.get
    if cmd == 'publish':
        publish(e('TAG', ''), images_arg(e('IMAGES', ''), source_only_arg(e('SOURCE_ONLY', ''))), e('SOURCE_TAG', 'sha-{commit}'), e('EXPECTED_DIGESTS', ''))
    elif cmd == 'resolve':
        resolve(e('TAG', ''), images_arg(e('IMAGES', ''), source_only_arg(e('SOURCE_ONLY', ''))), e('SOURCE_TAG', 'sha-{commit}'))
    elif cmd == 'report':
        report(e('VERSION', ''), e('COMMIT', ''), e('DIGESTS', ''), e('DEPLOY_ID', ''), e('RUNNING', ''), e('HEALTH', ''))
    else:
        raise Stop('usage: release.py publish|resolve|report')


if __name__ == '__main__':
    try:
        main(sys.argv)
    except Stop as err:
        print(f'::error::{err}')
        sys.exit(1)
