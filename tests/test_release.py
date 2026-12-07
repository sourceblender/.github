import importlib.util, json, os, pathlib, tempfile, unittest
spec = importlib.util.spec_from_file_location('release', pathlib.Path(__file__).parents[1] / 'scripts' / 'release.py')
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)

class Tags(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(r.parse_tag('v1.0.0'), 'v1.0.0')
        self.assertEqual(r.parse_tag('book-meeting-v1.2.3'), 'v1.2.3')
        for bad in ('1.0.0', 'v1.0', 'v01.0.0', 'v1.0.0-rc1', 'Book-v1.0.0', ''):
            with self.assertRaises(r.Stop):
                r.parse_tag(bad)

class Report(unittest.TestCase):
    def run_report(self, digests, running, health='healthy'):
        with tempfile.NamedTemporaryFile('w+', delete=False) as fh:
            os.environ['GITHUB_STEP_SUMMARY'] = fh.name
        try:
            r.report('v1.0.0', 'a' * 40, json.dumps(digests), 'dep1', json.dumps(running), health)
        finally:
            os.unlink(os.environ.pop('GITHUB_STEP_SUMMARY'))

    def test_match_passes(self):
        self.run_report({'img': 'sha256:1'}, {'img': 'sha256:1'})

    def test_mismatch_fails(self):
        with self.assertRaises(r.Stop):
            self.run_report({'img': 'sha256:1'}, {'img': 'sha256:2'})

    def test_missing_running_fails(self):
        with self.assertRaises(r.Stop):
            self.run_report({'img': 'sha256:1'}, {})

    def test_unhealthy_fails(self):
        with self.assertRaises(r.Stop):
            self.run_report({'img': 'sha256:1'}, {'img': 'sha256:1'}, 'degraded')

    def test_empty_report_fails(self):
        with self.assertRaises(r.Stop):
            self.run_report({}, {})

    def test_missing_deploy_id_fails(self):
        with self.assertRaises(r.Stop):
            r.report('v1.0.0', 'a' * 40, json.dumps({'img': 'sha256:1'}), '', json.dumps({'img': 'sha256:1'}), 'healthy')

    def test_observed_commit_matches_image(self):
        self.run_report({'pulse-app': 'sha256:1'}, {'pulse-app': 'a' * 40})
        with self.assertRaises(r.Stop):
            self.run_report({'pulse-app': 'sha256:1'}, {'pulse-app': 'b' * 40})

    def test_empty_running_fails(self):
        with self.assertRaises(r.Stop):
            self.run_report({'img': 'sha256:1'}, {})

    def test_commit_only_service(self):
        self.run_report({}, {'worker': 'a' * 40})
        with self.assertRaises(r.Stop):
            self.run_report({}, {'worker': 'b' * 40})

class Images(unittest.TestCase):
    def test_images(self):
        self.assertEqual(r.images_arg('a\n b \n\n'), ['a', 'b'])
        for bad in ('', 'Bad/Name', '../x'):
            with self.assertRaises(r.Stop):
                r.images_arg(bad)


class SourceOnlyWiring(unittest.TestCase):
    """The flag reaches release.py from the CLI env and from the workflow input."""

    def setUp(self):
        self.saved = r.resolve
        self.calls = []
        r.resolve = lambda tag, images, source_tag='sha-{commit}': self.calls.append((tag, images))

    def tearDown(self):
        r.resolve = self.saved

    def run_main(self, **envs):
        saved = {k: os.environ.get(k) for k in ('TAG', 'IMAGES', 'SOURCE_ONLY')}
        os.environ.update({'TAG': 'v1.0.0', 'IMAGES': '', 'SOURCE_ONLY': '', **envs})
        try:
            r.main(['release.py', 'resolve'])
        finally:
            for k, val in saved.items():
                if val is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = val

    def test_cli_source_only_true_resolves_with_no_images(self):
        self.run_main(SOURCE_ONLY='true')
        self.assertEqual(self.calls, [('v1.0.0', [])])

    def test_cli_without_source_only_refuses_no_images(self):
        with self.assertRaises(r.Stop):
            self.run_main()
        self.assertEqual(self.calls, [])

    def test_cli_source_only_with_images_refused(self):
        with self.assertRaises(r.Stop):
            self.run_main(SOURCE_ONLY='true', IMAGES='img')

    def test_workflow_passes_the_input_to_the_script(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / '.github/workflows/resolve-version.yml').read_text()
        self.assertIn('      source-only:\n', text)
        self.assertIn('type: boolean\n        default: false', text)
        self.assertIn('SOURCE_ONLY: ${{ inputs.source-only }}', text)


class PublishSourceOnlyWiring(unittest.TestCase):
    """publish takes the same explicit flag as resolve, from the CLI env and the workflow input."""

    def setUp(self):
        self.saved = r.publish
        self.calls = []
        r.publish = lambda tag, images, source_tag, expected_digests="": self.calls.append((tag, images))

    def tearDown(self):
        r.publish = self.saved

    def run_main(self, **envs):
        saved = {k: os.environ.get(k) for k in ('TAG', 'IMAGES', 'SOURCE_ONLY')}
        os.environ.update({'TAG': 'v1.0.0', 'IMAGES': '', 'SOURCE_ONLY': '', **envs})
        try:
            r.main(['release.py', 'publish'])
        finally:
            for k, val in saved.items():
                if val is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = val

    def test_cli_source_only_true_publishes_with_no_images(self):
        self.run_main(SOURCE_ONLY='true')
        self.assertEqual(self.calls, [('v1.0.0', [])])

    def test_cli_without_source_only_still_refuses_no_images(self):
        with self.assertRaises(r.Stop):
            self.run_main()
        self.assertEqual(self.calls, [])

    def test_cli_source_only_with_images_refused(self):
        with self.assertRaises(r.Stop):
            self.run_main(SOURCE_ONLY='true', IMAGES='img')
        self.assertEqual(self.calls, [])

    def test_workflow_passes_the_input_to_the_script(self):
        text = (pathlib.Path(__file__).resolve().parents[1] / '.github/workflows/publish-version.yml').read_text()
        self.assertIn('      source-only:\n', text)
        self.assertIn('type: boolean\n        default: false', text)
        self.assertIn('SOURCE_ONLY: ${{ inputs.source-only }}', text)
        self.assertNotIn('required: true\n      source-only', text)


if __name__ == '__main__':
    unittest.main()


class Publish(unittest.TestCase):
    def setUp(self):
        self.saved = (r.gh, r.tag_commit, r.registry_token, r.manifest, r.http, r.output, r.summary)
        r.tag_commit = lambda tag: 'a' * 40
        r.registry_token = lambda image, scope: 't'
        r.manifest = lambda image, ref, token: ('sha256:1', 'application/vnd.oci.image.manifest.v1+json', b'{}')
        r.output = lambda **kw: None
        r.summary = lambda text: None
        os.environ.update(GITHUB_TOKEN='x', GITHUB_REPOSITORY='o/r')

    def tearDown(self):
        (r.gh, r.tag_commit, r.registry_token, r.manifest, r.http, r.output, r.summary) = self.saved

    def test_release_lookup_error_fails(self):
        for code in (403, 500):
            r.gh = lambda path, code=code: (code, None)
            with self.assertRaises(r.Stop):
                r.publish('v1.0.0', ['img'], 'sha-{commit}')

    def test_existing_draft_fails(self):
        r.gh = lambda path: (200, {'draft': True, 'prerelease': False})
        with self.assertRaises(r.Stop):
            r.publish('v1.0.0', ['img'], 'sha-{commit}')

    def test_existing_published_passes(self):
        r.gh = lambda path: (200, {'draft': False, 'prerelease': False})
        r.publish('v1.0.0', ['img'], 'sha-{commit}')

    def test_source_only_publishes_the_release_and_reads_no_image(self):
        lookups = iter([(404, None), (200, {'draft': False, 'prerelease': False})])
        r.gh = lambda path: next(lookups)
        r.registry_token = lambda image, scope: self.fail('a source-only release asks the registry for nothing')
        r.manifest = lambda image, ref, token: self.fail('a source-only release reads no image')
        posted, seen = [], {}
        r.http = lambda url, headers, method='GET', body=None: (posted.append(json.loads(body)) or 201, None, b'')
        r.output = lambda **kw: seen.update(kw)
        r.publish('v1.0.0', [], 'sha-{commit}')
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0]['tag_name'], 'v1.0.0')
        self.assertIn('a' * 40, posted[0]['body'])
        self.assertIn(r.SOURCE_ONLY_NOTE, posted[0]['body'])
        self.assertEqual(seen['digests'], '{}')


class Resolve(unittest.TestCase):
    def setUp(self):
        self.saved = (r.gh, r.tag_commit, r.registry_token, r.manifest, r.output, r.summary)
        r.gh = lambda path: (200, {'draft': False, 'prerelease': False})
        r.tag_commit = lambda tag: 'a' * 40
        r.registry_token = lambda image, scope: 't'
        r.output = lambda **kw: None
        r.summary = lambda text: None

    def tearDown(self):
        (r.gh, r.tag_commit, r.registry_token, r.manifest, r.output, r.summary) = self.saved

    def test_alias_matches_commit_image(self):
        r.manifest = lambda image, ref, token: ('sha256:1', 'x', b'')
        r.resolve('v1.0.0', ['img'])

    def test_wrong_alias_fails(self):
        r.manifest = lambda image, ref, token: ('sha256:2' if ref == 'v1.0.0' else 'sha256:1', 'x', b'')
        with self.assertRaises(r.Stop):
            r.resolve('v1.0.0', ['img'])

    def test_source_tag_used(self):
        seen = []
        r.manifest = lambda image, ref, token: (seen.append(ref) or 'sha256:1', 'x', b'')
        r.resolve('book-meeting-v1.0.0', ['tool-book-meeting'], '{commit}')
        self.assertIn('a' * 40, seen)

    def test_source_only_release_resolves_the_commit(self):
        seen = {}
        r.output = lambda **kw: seen.update(kw)
        r.manifest = lambda image, ref, token: self.fail('a source-only release reads no image')
        r.resolve('v1.0.0', [])
        self.assertEqual(seen['commit'], 'a' * 40)
        self.assertEqual(seen['digests'], '{}')

    def test_source_only_still_needs_a_published_release(self):
        r.gh = lambda path: (200, {'draft': True, 'prerelease': False})
        with self.assertRaises(r.Stop):
            r.resolve('v1.0.0', [])

    def test_only_an_explicit_source_only_allows_no_images(self):
        self.assertEqual(r.images_arg('', source_only=True), [])
        with self.assertRaises(r.Stop):
            r.images_arg('')

    def test_source_only_refuses_images(self):
        with self.assertRaises(r.Stop):
            r.images_arg('img', source_only=True)

    def test_source_only_flag_values(self):
        self.assertTrue(r.source_only_arg('true'))
        self.assertFalse(r.source_only_arg('false'))
        self.assertFalse(r.source_only_arg(''))
        with self.assertRaises(r.Stop):
            r.source_only_arg('yes')


class QualifiedPublish(unittest.TestCase):
    setUp = Publish.setUp
    tearDown = Publish.tearDown

    def test_a_mismatch_on_the_last_image_writes_no_alias(self):
        expected = {"one": "sha256:"+"a"*64, "two": "sha256:"+"b"*64}
        r.manifest = lambda image, ref, token: (None, "x", b"") if ref == "v1.0.0" else ("sha256:"+"a"*64, "x", b"verified")
        r.http = lambda *a, **kw: self.fail("no write is allowed before every qualified digest matches")
        with self.assertRaisesRegex(r.Stop, "qualified digest"):
            r.publish("v1.0.0", ["one", "two"], "sha-{commit}", json.dumps(expected))

    def test_invalid_expected_sets_fail_before_registry_access(self):
        r.registry_token = lambda *a: self.fail("invalid qualification must not access the registry")
        for raw in ("null", "[]", "bad", "{}", '{"one":"latest"}', json.dumps({"foreign":"sha256:"+"a"*64})):
            with self.subTest(raw=raw), self.assertRaises(r.Stop):
                r.publish("v1.0.0", ["one"], "sha-{commit}", raw)

    def test_publication_uses_frozen_qualified_bytes_if_source_moves(self):
        expected = {"one": "sha256:"+"a"*64, "two": "sha256:"+"b"*64}
        written, reads = {}, {}
        def manifest(image, ref, token):
            if ref == "v1.0.0":
                return (expected[image] if image in written else None, "x", b"")
            reads[image] = reads.get(image, 0)+1
            # A second source read would get a different manifest and must not be used.
            return (expected[image] if reads[image] == 1 else "sha256:"+"c"*64, "x", image.encode())
        def put(url, headers, method, body):
            self.assertEqual(reads, {"one":1, "two":1})
            image = url.split("/manifests/")[0].rsplit("/",1)[1]
            written[image] = body
            return 201, None, b""
        r.manifest, r.http = manifest, put
        r.gh = lambda _: (200, {"draft":False, "prerelease":False})
        r.publish("v1.0.0", ["one", "two"], "sha-{commit}", json.dumps(expected))
        self.assertEqual(written, {"one":b"one", "two":b"two"})

    def test_cli_passes_expected_digests(self):
        from unittest.mock import patch
        expected = json.dumps({"one":"sha256:"+"a"*64})
        with patch.object(r, "publish") as publish, patch.dict(os.environ, {
            "TAG":"v1.0.0", "IMAGES":"one", "SOURCE_ONLY":"", "EXPECTED_DIGESTS":expected
        }):
            r.main(["release.py", "publish"])
            self.assertEqual(publish.call_args.args[3], expected)
