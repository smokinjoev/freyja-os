"""Credential fallback and secret-safe failure tests for Smith's read-only probe."""
import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/home-assistant-maintenance/scripts/ha-status.py'
spec = importlib.util.spec_from_file_location('ha_status', SCRIPT)
status = importlib.util.module_from_spec(spec)
spec.loader.exec_module(status)


class StatusTests(unittest.TestCase):
    def test_rejected_discovered_token_falls_back_without_argv_secret(self):
        results = [subprocess.CompletedProcess([], 2, '{"probe_error":"authentication"}'),
                   subprocess.CompletedProcess([], 0, '{"core":{"state":"RUNNING"}}')]
        with patch.object(status, 'token_candidates', return_value=iter(['old-secret', 'new-secret'])), \
                patch.object(status.subprocess, 'run', side_effect=results) as run:
            self.assertEqual(status.run_probe()['core']['state'], 'RUNNING')
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertNotIn('secret', ' '.join(call.args[0]))
                self.assertIn(json.loads(call.kwargs['input'])['token'], ['old-secret', 'new-secret'])

    def test_operator_token_does_not_fall_back(self):
        with patch.dict(status.os.environ, {'HOME_ASSISTANT_ACCESS_TOKEN': 'explicit-secret'}), \
                patch.object(status, 'docker_json') as inspect:
            self.assertEqual(list(status.token_candidates()), ['explicit-secret'])
            inspect.assert_not_called()

    def test_transport_failure_is_not_retried_as_auth(self):
        result = subprocess.CompletedProcess([], 2, '{"probe_error":"TimeoutError"}', 'private-secret')
        with patch.object(status, 'token_candidates', return_value=iter(['a', 'b'])), \
                patch.object(status.subprocess, 'run', return_value=result) as run:
            with self.assertRaises(RuntimeError) as error:
                status.run_probe()
            self.assertNotIn('private-secret', str(error.exception))
            self.assertEqual(run.call_count, 1)

    def test_invalid_subprocess_output_is_not_exposed(self):
        result = subprocess.CompletedProcess([], 2, 'private-secret', 'other-secret')
        with patch.object(status, 'token_candidates', return_value=iter(['a'])), \
                patch.object(status.subprocess, 'run', return_value=result):
            with self.assertRaises(RuntimeError) as error:
                status.run_probe()
            self.assertNotIn('secret', str(error.exception))


if __name__ == '__main__':
    unittest.main()
