# coding: utf-8

# Unit tests of the upload of the tested packages (standard library only, no request sent)
# Usage: python3 -m unittest discover -s python/tests

# Import libraries
import io
import os
import re
import sys
import json
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import classes
from src.controllers.Upload import Upload

class UploadTests(unittest.TestCase):
    #-----------------------------------------------------------------------------------------------
    #
    #   Write a package file and its manifest
    #
    #-----------------------------------------------------------------------------------------------
    def writePackage(self, directory: str, target: str, file: str):
        os.makedirs(directory, exist_ok = True)

        with open(directory + '/' + file, 'w', encoding = 'utf-8') as stream:
            stream.write('package')

        with open(directory + '/' + file + '.json', 'w', encoding = 'utf-8') as stream:
            json.dump({'name': file.split('_')[0], 'target': target, 'file': file, 'repository': {'id': 3, 'snapshot': 10}}, stream)

    #-----------------------------------------------------------------------------------------------
    #
    #   Mocked API client: uploads accepted, rebuild task #42 going through the given statuses
    #
    #-----------------------------------------------------------------------------------------------
    def request(self, statuses: list, uploaded: bool = True):
        request = mock.MagicMock()
        request.postFiles.return_value = {'data': {'uploaded': ['package'] if uploaded else [], 'ignored': [] if uploaded else ['package']}, 'meta': {}}
        request.post.return_value      = {'data': {'id': 42, 'action': 'rebuild', 'status': 'queued'}, 'meta': {}}
        request.get.side_effect        = [{'data': {'id': 42, 'status': status}, 'meta': {}} for status in statuses]

        return request

    def run_upload(self, directory: str, request: mock.MagicMock, testsDir: str = None):
        with mock.patch.dict(os.environ, {'REPO_UPLOAD_API_KEY': 'test'}), \
             mock.patch('src.controllers.Upload.HttpRequest', return_value = request), \
             mock.patch('src.controllers.Upload.time.sleep'), \
             mock.patch('sys.stdout', new_callable = io.StringIO) as stdout:
            exitCode = Upload(directory + '/dist', 'http://localhost', testsDir, False).run()

        return exitCode, re.sub(r'\x1b\[[0-9;]*m', '', stdout.getvalue())

    def writeTests(self, path: str, target: str, packages: list, error: str = None):
        os.makedirs(os.path.dirname(path), exist_ok = True)

        with open(path, 'w', encoding = 'utf-8') as stream:
            json.dump({'target': target, 'arch': 'x86_64', 'error': error, 'packages': packages}, stream)


    #-----------------------------------------------------------------------------------------------
    #
    #   Only the packages that passed every test are uploaded
    #
    #-----------------------------------------------------------------------------------------------
    def test_tested_packages_only(self):
        with tempfile.TemporaryDirectory() as directory:
            self.writePackage(directory + '/dist/debian12', 'debian12', 'good_1.0-1_amd64.deb')
            self.writePackage(directory + '/dist/debian12', 'debian12', 'bad_1.0-1_amd64.deb')
            self.writePackage(directory + '/dist/debian12', 'debian12', 'untested_1.0-1_amd64.deb')

            passed = lambda file: {'name': file.split('_')[0], 'file': file, 'build_target': 'debian12', 'status': 'passed'}
            failed = lambda file: {'name': file.split('_')[0], 'file': file, 'build_target': 'debian12', 'status': 'failed'}

            self.writeTests(directory + '/tests/debian12.json', 'debian12', [passed('good_1.0-1_amd64.deb'), passed('bad_1.0-1_amd64.deb')])
            self.writeTests(directory + '/tests/ubuntu24.04.json', 'ubuntu24.04', [passed('good_1.0-1_amd64.deb'), failed('bad_1.0-1_amd64.deb')])

            request = self.request(['done'])

            exitCode, output = self.run_upload(directory, request, directory + '/tests')

        uploaded = [os.path.basename(call[0][2][0]) for call in request.postFiles.call_args_list]

        self.assertEqual(uploaded, ['good_1.0-1_amd64.deb'])
        self.assertEqual(exitCode, 1)

        self.assertIn('bad_1.0-1_amd64.deb (debian12): ignored, tests failed on ubuntu24.04 x86_64', output)
        self.assertIn('untested_1.0-1_amd64.deb (debian12): ignored, not tested', output)


    #-----------------------------------------------------------------------------------------------
    #
    #   A test job that failed before testing the packages blocks the upload
    #
    #-----------------------------------------------------------------------------------------------
    def test_failed_test_job(self):
        with tempfile.TemporaryDirectory() as directory:
            self.writePackage(directory + '/dist/debian12', 'debian12', 'good_1.0-1_amd64.deb')
            self.writeTests(directory + '/tests/el9.json', 'el9', [], error = 'no test results')

            with mock.patch.dict(os.environ, {'REPO_UPLOAD_API_KEY': 'test'}), mock.patch('sys.stdout', new_callable = io.StringIO):
                with self.assertRaisesRegex(Exception, 'test job el9 x86_64 failed'):
                    Upload(directory + '/dist', 'http://localhost', directory + '/tests', False).run()


    #-----------------------------------------------------------------------------------------------
    #
    #   API v3 routes, then the rebuild task is followed until it is done
    #
    #-----------------------------------------------------------------------------------------------
    def test_rebuild_task_done(self):
        with tempfile.TemporaryDirectory() as directory:
            self.writePackage(directory + '/dist/debian12', 'debian12', 'good_1.0-1_amd64.deb')
            request          = self.request(['queued', 'running', 'done'])
            exitCode, output = self.run_upload(directory, request)

        snapshotUrl = 'http://localhost/api/v3/repositories/local/3/snapshots/10'

        self.assertEqual(exitCode, 0)
        self.assertEqual(request.postFiles.call_args[0][0], snapshotUrl + '/packages')
        self.assertEqual(request.postFiles.call_args[0][1], 'packages[]')
        self.assertEqual(request.postFiles.call_args[0][3], {'ignore_if_exists': 'true'})
        request.post.assert_called_once_with(snapshotUrl + '/rebuild', {'gpg_sign': True})
        self.assertEqual(request.get.call_count, 3)
        request.get.assert_called_with('http://localhost/api/v3/tasks/42')
        self.assertIn('local repository #3, snapshot #10 (task #42): Done', output)


    #-----------------------------------------------------------------------------------------------
    #
    #   A rebuild task ending with an error fails the upload
    #
    #-----------------------------------------------------------------------------------------------
    def test_rebuild_task_error(self):
        with tempfile.TemporaryDirectory() as directory:
            self.writePackage(directory + '/dist/debian12', 'debian12', 'good_1.0-1_amd64.deb')
            exitCode, output = self.run_upload(directory, self.request(['running', 'error']))

        self.assertEqual(exitCode, 1)
        self.assertIn('task #42 ended with status error', output)


    #-----------------------------------------------------------------------------------------------
    #
    #   No rebuild when every package already exists in the snapshot
    #
    #-----------------------------------------------------------------------------------------------
    def test_already_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            self.writePackage(directory + '/dist/debian12', 'debian12', 'good_1.0-1_amd64.deb')
            request          = self.request([], uploaded = False)
            exitCode, output = self.run_upload(directory, request)

        self.assertEqual(exitCode, 0)
        request.post.assert_not_called()
        self.assertIn('good_1.0-1_amd64.deb (debian12): ignored, already exists', output)
        self.assertIn('Rebuilding repository metadata: skipped, no new package', output)


if __name__ == '__main__':
    unittest.main()
