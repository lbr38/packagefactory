# coding: utf-8

# Import libraries
import os
import glob
import json
import time
import traceback

# Import classes
from src.controllers.App.Color import Fore, Style
from src.controllers.HttpRequest import HttpRequest

class Upload:
    #-----------------------------------------------------------------------------------------------
    #
    #   Upload the built packages (described by their manifests) to Repomanager (API v3, local
    #   repositories), then rebuild the metadata of each snapshot once and wait for the rebuild tasks
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, inputDir: str, url: str, testsDir: str, debug: bool, taskTimeout: int = 3600, taskInterval: int = 5):
        self.inputDir     = inputDir
        self.url          = url.rstrip('/')
        self.testsDir     = testsDir
        self.debug        = debug
        self.taskTimeout  = taskTimeout
        self.taskInterval = taskInterval


    #-----------------------------------------------------------------------------------------------
    #
    #   Read the test results: {(build target, package file): [(test target, status), ...]}
    #   (None if the tests are not required)
    #
    #-----------------------------------------------------------------------------------------------
    def readTests(self):
        if self.testsDir is None:
            return None

        tests = {}
        files = sorted(glob.glob(os.path.join(self.testsDir, '**', '*.json'), recursive = True))

        for resultsFile in files:
            try:
                with open(resultsFile, encoding = 'utf-8') as file:
                    results = json.load(file)

                label = results['target'] + ' ' + results['arch']

                # A test job failed before testing the packages: they cannot be considered tested
                if results.get('error'):
                    raise Exception('test job ' + label + ' failed: ' + results['error'])

                for package in results.get('packages', []):
                    key = (package['build_target'], package['file'])
                    tests.setdefault(key, []).append((label, package['status']))

            except Exception as e:
                raise Exception('invalid test results ' + resultsFile + ': ' + str(e))

        return tests


    #-----------------------------------------------------------------------------------------------
    #
    #   Run the upload, return the exit code
    #
    #-----------------------------------------------------------------------------------------------
    def run(self):
        failed       = False
        repositories = {}
        manifests    = sorted(glob.glob(os.path.join(self.inputDir, '**', '*.json'), recursive = True))

        if not manifests:
            print('No package to upload in ' + self.inputDir)
            return 0

        apiKey = os.environ.get('REPO_UPLOAD_API_KEY', '')

        if apiKey == '':
            raise Exception('missing API key: REPO_UPLOAD_API_KEY environment variable is not set')

        if self.url == '':
            raise Exception('missing Repomanager URL: --url option or REPO_UPLOAD_URL environment variable is not set')

        tests = self.readTests()

        # Group packages by repository
        print('\nPackages:')

        for manifestFile in manifests:
            try:
                with open(manifestFile, encoding = 'utf-8') as file:
                    manifest = json.load(file)

                package = os.path.join(os.path.dirname(manifestFile), manifest['file'])
                label   = manifest['file'] + ' (' + manifest['target'] + ')'

                if not os.path.isfile(package):
                    raise Exception('package file not found: ' + package)

            except Exception as e:
                print(' ▪ ' + manifestFile + ': ' + Fore.YELLOW + 'Error: invalid manifest: ' + str(e) + Style.RESET_ALL)
                failed = True
                continue

            if manifest.get('repository') is None:
                print(' ▪ ' + label + ': ' + Fore.YELLOW + 'ignored, no repository configured for ' + manifest['target'] + Style.RESET_ALL)
                continue

            # Only the packages that passed every installation test are uploaded
            if tests is not None:
                results  = tests.get((manifest['target'], manifest['file']), [])
                failures = [system for system, status in results if status != 'passed']

                if not results:
                    print(' ▪ ' + label + ': ' + Fore.YELLOW + 'ignored, not tested' + Style.RESET_ALL)
                    failed = True
                    continue

                if failures:
                    print(' ▪ ' + label + ': ' + Fore.YELLOW + 'ignored, tests failed on ' + ', '.join(failures) + Style.RESET_ALL)
                    failed = True
                    continue

            repository = manifest['repository']
            key        = (repository['id'], repository['snapshot'])

            print(' ▪ ' + label + ': ' + self.repositoryLabel(key))
            repositories.setdefault(key, []).append((package, label))

        # Upload packages, then launch the metadata rebuild of each snapshot once
        request = HttpRequest(apiKey)
        tasks   = []

        for key, packages in repositories.items():
            snapshotUrl = self.url + '/api/v3/repositories/local/' + str(key[0]) + '/snapshots/' + str(key[1])
            uploaded    = 0

            print('\nRepository ' + Fore.GREEN + self.repositoryLabel(key) + Style.RESET_ALL)

            for package, label in packages:
                print(' ▪ Uploading ' + label + ':', end = ' ')

                try:
                    response = request.postFiles(snapshotUrl + '/packages', 'packages[]', [package], {'ignore_if_exists': 'true'})
                    data     = response.get('data') if isinstance(response.get('data'), dict) else {}

                    # One package per request: not uploaded means it already exists in the snapshot
                    if data.get('uploaded'):
                        print(Fore.GREEN + 'Done' + Style.RESET_ALL)
                        uploaded += 1
                    else:
                        print(Fore.YELLOW + 'ignored, already exists' + Style.RESET_ALL)

                except Exception as e:
                    self.printError(e)
                    failed = True

            print(' ▪ Rebuilding repository metadata:', end = ' ')

            if uploaded == 0:
                print('skipped, no new package')
                continue

            try:
                response = request.post(snapshotUrl + '/rebuild', {'gpg_sign': True})
                taskId   = response['data']['id']
                print(Fore.GREEN + 'task #' + str(taskId) + ' launched' + Style.RESET_ALL)
                tasks.append((key, taskId))
            except Exception as e:
                self.printError(e)
                failed = True

        # Wait for the rebuild tasks (they run in the background on Repomanager)
        if tasks:
            print('\nRebuild tasks:')

        for key, taskId in tasks:
            print(' ▪ ' + self.repositoryLabel(key) + ' (task #' + str(taskId) + '):', end = ' ', flush = True)

            try:
                self.waitTask(request, taskId)
                print(Fore.GREEN + 'Done' + Style.RESET_ALL)
            except Exception as e:
                self.printError(e)
                failed = True

        return 1 if failed else 0


    #-----------------------------------------------------------------------------------------------
    #
    #   Wait for a task to end, raise an exception if it did not end with the 'done' status
    #
    #-----------------------------------------------------------------------------------------------
    def waitTask(self, request: HttpRequest, taskId: int):
        deadline = time.time() + self.taskTimeout
        status   = ''

        while time.time() < deadline:
            response = request.get(self.url + '/api/v3/tasks/' + str(taskId))
            status   = str(response['data']['status'])

            if status == 'done':
                return

            if status in ['error', 'stopped']:
                raise Exception('task #' + str(taskId) + ' ended with status ' + status)

            time.sleep(self.taskInterval)

        raise Exception('task #' + str(taskId) + ' did not end after ' + str(self.taskTimeout) + 's (status ' + status + ')')


    #-----------------------------------------------------------------------------------------------
    #
    #   Print helpers
    #
    #-----------------------------------------------------------------------------------------------
    def repositoryLabel(self, key: tuple):
        return 'local repository #' + str(key[0]) + ', snapshot #' + str(key[1])

    def printError(self, error: Exception):
        print(Fore.YELLOW + 'Error: ' + str(error) + Style.RESET_ALL)

        if self.debug:
            print('\nStack trace:\n' + traceback.format_exc())
