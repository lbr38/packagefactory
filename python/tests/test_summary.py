# coding: utf-8

# Unit tests of the build summary (standard library only)
# Usage: python3 -m unittest discover -s python/tests

# Import libraries
import io
import os
import sys
import json
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import classes
from src.controllers.Summary import Summary

class FakeSystem:
    def __init__(self, target: str, arch: str):
        self.target     = target
        self.arch       = arch
        self.prettyName = target


class SummaryTests(unittest.TestCase):
    #-----------------------------------------------------------------------------------------------
    #
    #   Write the results of several systems, then summarize them
    #
    #-----------------------------------------------------------------------------------------------
    def test_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            error = 'build commands failed (exit code 1):\n' + '\n'.join('line ' + str(index) for index in range(100))

            Summary.writeResults(directory + '/el10-x86_64.json', FakeSystem('el10', 'x86_64'), [
                {'name': 'tool', 'status': 'failed', 'version': None, 'repository': None, 'error': error},
            ])
            Summary.writeResults(directory + '/el8-x86_64.json', FakeSystem('el8', 'x86_64'), [
                {'name': 'tool', 'status': 'built', 'version': '1.0', 'repository': None, 'error': None},
            ])

            with open(directory + '/debian11-armv7l.json', 'w', encoding = 'utf-8') as file:
                json.dump({'target': 'debian11', 'arch': 'armv7l', 'error': 'job failed'}, file)

            # Long errors are shortened
            with open(directory + '/el10-x86_64.json', encoding = 'utf-8') as file:
                self.assertEqual(len(json.load(file)['packages'][0]['error'].splitlines()), 42)

            with mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': directory + '/summary.md'}), mock.patch('sys.stdout', new_callable = io.StringIO):
                self.assertEqual(Summary(directory, 'Build summary').run(), 0)

            with open(directory + '/summary.md', encoding = 'utf-8') as file:
                markdown = file.read()

        self.assertIn('**3 builds: 1 OK, 2 failed** (packages: 1 built, 0 ignored, 1 failed)', markdown)

        # Natural order of the targets (el8 before el10)
        rows = [line for line in markdown.splitlines() if line.startswith('| debian') or line.startswith('| el')]
        self.assertEqual(rows, [
            '| debian11 | armv7l | **job failed** | - |',
            '| el8 | x86_64 | OK | 1.0 (no repository) |',
            '| el10 | x86_64 | **1 failed** | **failed** |',
        ])
        self.assertIn('<summary>el10 x86_64: tool: build commands failed (exit code 1)</summary>', markdown)

    #-----------------------------------------------------------------------------------------------
    #
    #   Test results: one result per tested package file, origin shown when built on another target
    #
    #-----------------------------------------------------------------------------------------------
    def test_tests_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            Summary.writeResults(directory + '/results/debian12-x86_64.json', FakeSystem('debian12', 'x86_64'), [
                {'name': 'tool', 'status': 'built', 'version': '1.0', 'repository': {'id': 1, 'snapshot': 10}, 'error': None},
            ])
            Summary.writeResults(directory + '/tests/debian12-x86_64.json', FakeSystem('debian12', 'x86_64'), [
                {'name': 'tool', 'status': 'passed', 'version': '1.0', 'file': 'tool_1.0-1_amd64.deb',
                 'build_target': 'debian12', 'build_arch': 'x86_64', 'error': None},
            ])
            Summary.writeResults(directory + '/tests/ubuntu24.04-x86_64.json', FakeSystem('ubuntu24.04', 'x86_64'), [
                {'name': 'tool', 'status': 'failed', 'version': '1.0', 'file': 'tool_1.0-1_amd64.deb',
                 'build_target': 'debian12', 'build_arch': 'x86_64', 'error': 'test commands failed (exit code 1):\nmissing library'},
            ])

            with open(directory + '/tests/el9-x86_64.json', 'w', encoding = 'utf-8') as file:
                json.dump({'target': 'el9', 'arch': 'x86_64', 'error': 'systemd did not start'}, file)

            with mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': directory + '/summary.md'}), mock.patch('sys.stdout', new_callable = io.StringIO):
                self.assertEqual(Summary(directory + '/results', 'Build summary', directory + '/tests').run(), 0)

            with open(directory + '/summary.md', encoding = 'utf-8') as file:
                markdown = file.read()

        self.assertIn('### Installation tests', markdown)
        self.assertIn('**3 systems: 1 OK, 2 failed** (packages: 1 passed, 1 failed)', markdown)
        self.assertIn('| debian12 | x86_64 | OK | passed |', markdown)
        self.assertIn('| ubuntu24.04 | x86_64 | **1 failed** | **failed** (debian12) |', markdown)
        self.assertIn('| el9 | x86_64 | **job failed** | - |', markdown)
        self.assertIn('<summary>ubuntu24.04 x86_64: tool (built on debian12): test commands failed (exit code 1)</summary>', markdown)

    def test_no_test_results(self):
        with tempfile.TemporaryDirectory() as directory:
            Summary.writeResults(directory + '/results/el9-x86_64.json', FakeSystem('el9', 'x86_64'), [])

            with mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': directory + '/summary.md'}), mock.patch('sys.stdout', new_callable = io.StringIO):
                Summary(directory + '/results', 'Build summary', directory + '/tests').run()

            with open(directory + '/summary.md', encoding = 'utf-8') as file:
                self.assertIn('No test results.', file.read())

    def test_no_results(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(Exception, 'no build results'):
                Summary(directory, 'Build summary').run()


if __name__ == '__main__':
    unittest.main()
