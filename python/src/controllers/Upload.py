# coding: utf-8

# Import libraries
import os
import glob
import json
import traceback

# Import classes
from src.controllers.App.Color import Fore, Style
from src.controllers.HttpRequest import HttpRequest

class Upload:
    #-----------------------------------------------------------------------------------------------
    #
    #   Upload the built packages (described by their manifests) to Repomanager, then rebuild the
    #   metadata of each repository once
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, inputDir: str, url: str, debug: bool):
        self.inputDir = inputDir
        self.url      = url.rstrip('/')
        self.debug    = debug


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

            if manifest.get('repository_id') is None:
                print(' ▪ ' + label + ': ' + Fore.YELLOW + 'ignored, no repository configured for ' + manifest['target'] + Style.RESET_ALL)
                continue

            print(' ▪ ' + label + ': repository ' + str(manifest['repository_id']))
            repositories.setdefault(manifest['repository_id'], []).append((package, label))

        # Upload packages, then rebuild each repository metadata once
        request = HttpRequest(apiKey)

        for repositoryId, packages in repositories.items():
            snapshotUrl = self.url + '/api/v2/snapshot/' + str(repositoryId)
            uploaded    = 0

            print('\nRepository ' + Fore.GREEN + str(repositoryId) + Style.RESET_ALL)

            for package, label in packages:
                print(' ▪ Uploading ' + label + ':', end = ' ')

                try:
                    messages = request.postFile(snapshotUrl + '/upload', package, {'ignore-if-exists': 'true'})
                    print(Fore.GREEN + 'Done' + Style.RESET_ALL)
                    self.printMessages(messages)
                    uploaded += 1
                except Exception as e:
                    self.printError(e)
                    failed = True

            if uploaded == 0:
                continue

            print(' ▪ Rebuilding repository metadata:', end = ' ')

            try:
                messages = request.put(snapshotUrl + '/rebuild', {'gpgSign': 'true'})
                print(Fore.GREEN + 'Done' + Style.RESET_ALL)
                self.printMessages(messages)
            except Exception as e:
                self.printError(e)
                failed = True

        return 1 if failed else 0


    #-----------------------------------------------------------------------------------------------
    #
    #   Print helpers
    #
    #-----------------------------------------------------------------------------------------------
    def printMessages(self, messages: list):
        for message in messages:
            print('   ' + message)

    def printError(self, error: Exception):
        print(Fore.YELLOW + 'Error: ' + str(error) + Style.RESET_ALL)

        if self.debug:
            print('\nStack trace:\n' + traceback.format_exc())
