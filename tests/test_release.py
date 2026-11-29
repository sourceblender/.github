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

if __name__ == '__main__':
    unittest.main()
