import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.job_times import report

spec = importlib.util.spec_from_file_location("budget", Path(__file__).resolve().parents[1] / "runner-budget/budget.py")
budget = importlib.util.module_from_spec(spec)
spec.loader.exec_module(budget)


class CapacityTest(unittest.TestCase):
    def test_limits(self):
        for cpu, gib, slots, cost, cap, expected in [
            (10, 16, 2, 4, 4, 2), (10, 16, 2, 6, 3, 1),
            (32, 128, 2, 4, 4, 4), (4, 128, 1, 4, 4, 2),
            (8, 0, 2, 4, 4, 1), (1, 1, 2, 4, 4, 1),
        ]:
            self.assertEqual(budget.workers(cpu, gib * budget.GIB, slots, cost, cap), expected)

    def test_service_limits_and_outputs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(budget, "workers", return_value=1) as size:
            output, summary = Path(tmp) / "out", Path(tmp) / "summary"
            budget.main(dict(DEFAULT_SLOTS="1", MAX_WORKERS="4", GIB_PER_WORKER="4",
                             PULSE_RUNNER_SLOTS="2", PULSE_RUNNER_PARALLEL_MAX="1",
                             GITHUB_OUTPUT=output, GITHUB_STEP_SUMMARY=summary))
            self.assertEqual(size.call_args.args[2:], (2, 4, 1))
            self.assertEqual(output.read_text(), "workers=1\n")
            self.assertIn("2 slots", summary.read_text())

    def test_bad_config(self):
        for value in ("0", "-1", "01", "1\n", "1000", ""):
            with self.assertRaises(ValueError):
                budget.positive("slots", value)

    def test_timing(self):
        job = dict(runner_name="example", name="test", created_at="2026-01-01T00:00:00Z",
                   started_at="2026-01-01T00:01:00Z", completed_at="2026-01-01T00:03:00Z")
        self.assertEqual(report([{"jobs": [job, {}, dict(job, completed_at=None)]},
                                 {"jobs": [dict(job, created_at=None)]}]),
                         [(120, 60, "test"), (120, None, "test")])
