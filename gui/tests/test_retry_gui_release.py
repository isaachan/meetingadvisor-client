import importlib.util
import unittest
from pathlib import Path

SCRIPT = (Path(__file__).resolve().parents[2] /
          '.github' / 'scripts' / 'retry_gui_release.py')


def load_script():
    spec = importlib.util.spec_from_file_location('retry_gui_release', SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RetryGuiReleaseTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_script()

    def test_starved_job_detection_covers_all_job_names(self):
        for name in ('check', 'quality / module (gui, 3.11)',
                     'build-macos', 'build-windows', 'release'):
            with self.subTest(name=name):
                self.assertTrue(self.mod.is_starved({
                    'name': name, 'conclusion': 'cancelled',
                    'runner_id': 0, 'steps': []}))

    def test_starved_requires_cancelled_no_runner_and_no_steps(self):
        base = {'name': 'quality / module (gui, 3.11)',
                'conclusion': 'cancelled', 'runner_id': 0, 'steps': []}
        cases = [
            ({**base, 'conclusion': 'failure'}, False),
            ({**base, 'conclusion': 'success'}, False),
            ({**base, 'runner_id': 42}, False),
            ({**base, 'steps': [{'name': 'Set up job'}]}, False),
        ]
        for job, expected in cases:
            with self.subTest(job=job):
                self.assertEqual(self.mod.is_starved(job), expected)

    def test_retryable_only_when_cleanup_is_limited_to_starved_jobs(self):
        jobs = [
            {'name': 'check', 'conclusion': 'cancelled',
             'runner_id': 0, 'steps': []},
            {'name': 'quality', 'conclusion': 'skipped',
             'runner_id': 0, 'steps': []},
        ]
        self.assertTrue(self.mod.retryable(jobs))
        self.assertFalse(self.mod.retryable([
            {'name': 'build-macos', 'conclusion': 'failure',
             'runner_id': 1, 'steps': []},
        ]))
        jobs.append({'name': 'build-windows', 'conclusion': 'failure',
                     'runner_id': 1, 'steps': [{'name': 'Build'}]})
        self.assertFalse(self.mod.retryable(jobs))


if __name__ == '__main__':
    unittest.main()
