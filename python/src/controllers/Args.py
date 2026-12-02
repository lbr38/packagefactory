# coding: utf-8

# Import libraries
import os
import re
import argparse
import tempfile

class Args:
    #-----------------------------------------------------------------------------------------------
    #
    #   Parse arguments
    #
    #-----------------------------------------------------------------------------------------------
    def parse(self):
        # Options available for every command
        common = argparse.ArgumentParser(add_help = False)
        common.add_argument('--debug', action = 'store_true', help = 'print the build commands output and the stack traces')

        parser = argparse.ArgumentParser(
            prog        = 'packaging.py',
            description = 'Build deb and rpm packages from the YAML package definitions, and upload them to Repomanager.'
        )
        subparsers = parser.add_subparsers(dest = 'command', metavar = 'COMMAND')

        # Check
        subparsers.add_parser('check', parents = [common], help = 'validate the package definitions (nothing is executed)')

        # Build
        build = subparsers.add_parser('build', parents = [common], help = 'build the packages for the current distribution and architecture (in a disposable container only)')
        build.add_argument('--package', action = 'append', default = [], metavar = 'NAME', help = 'package to build, can be repeated or comma separated (default: every package except the disabled ones)')
        build.add_argument('--output', default = 'dist', metavar = 'DIR', help = 'directory where the packages and their manifests are written (default: dist)')
        build.add_argument('--workdir', default = tempfile.gettempdir() + '/packaging', metavar = 'DIR', help = 'work directory (default: ' + tempfile.gettempdir() + '/packaging)')
        build.add_argument('--arch-only', action = 'store_true', help = 'skip the architecture independent packages (built on the main architecture only)')
        build.add_argument('--results', default = None, metavar = 'FILE', help = 'JSON file where the result of each package is written (read by the summary command)')

        # Test
        test = subparsers.add_parser('test', parents = [common], help = 'install, test and purge the built packages published for the current distribution (in a disposable container with systemd only)')
        test.add_argument('--input', default = 'dist', metavar = 'DIR', help = 'directory containing the built packages and their manifests, every build included (default: dist)')
        test.add_argument('--package', action = 'append', default = [], metavar = 'NAME', help = 'package to test, can be repeated or comma separated (default: every built package)')
        test.add_argument('--workdir', default = tempfile.gettempdir() + '/packaging-tests', metavar = 'DIR', help = 'work directory (default: ' + tempfile.gettempdir() + '/packaging-tests)')
        test.add_argument('--results', default = None, metavar = 'FILE', help = 'JSON file where the result of each package is written (read by the summary and upload commands)')

        # Upload
        upload = subparsers.add_parser('upload', parents = [common], help = 'upload the built packages to Repomanager (REPO_UPLOAD_API_KEY environment variable required)')
        upload.add_argument('--input', default = 'dist', metavar = 'DIR', help = 'directory containing the built packages and their manifests (default: dist)')
        upload.add_argument('--url', default = os.environ.get('REPO_UPLOAD_URL', ''), help = 'Repomanager URL (default: REPO_UPLOAD_URL environment variable)')
        upload.add_argument('--tests', default = None, metavar = 'DIR', help = 'directory containing the test results files: only the packages that passed every test are uploaded')

        # Summary
        summary = subparsers.add_parser('summary', parents = [common], help = 'summarize the build results files (written to the GitHub Actions job summary when available)')
        summary.add_argument('--input', default = 'results', metavar = 'DIR', help = 'directory containing the build results files (default: results)')
        summary.add_argument('--title', default = 'Build summary', help = 'summary title (default: Build summary)')
        summary.add_argument('--tests', default = None, metavar = 'DIR', help = 'directory containing the test results files (optional)')

        args = parser.parse_args()

        if args.command is None:
            parser.print_usage()
            raise Exception('argument parsing error: a command is required (check, build, test, upload or summary)')

        self.command  = args.command
        self.debug    = args.debug
        self.packages = []

        if self.command == 'build':
            self.output   = args.output
            self.workdir  = args.workdir
            self.archOnly = args.arch_only
            self.results  = args.results

            for value in args.package:
                self.packages += [name for name in re.split(r'[\s,]+', value) if name != '']

        if self.command == 'test':
            self.input   = args.input
            self.workdir = args.workdir
            self.results = args.results

            for value in args.package:
                self.packages += [name for name in re.split(r'[\s,]+', value) if name != '']

        if self.command == 'upload':
            self.input = args.input
            self.url   = args.url
            self.tests = args.tests

        if self.command == 'summary':
            self.input = args.input
            self.title = args.title
            self.tests = args.tests
