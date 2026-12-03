#!/usr/bin/python3
# coding: utf-8

# TODO :
# - sur repomanager ajouter une option pour choisir quoi faire lorsque le paquet existe déjà sur le repo cible
# - si la branche de push est "devel" alors il faut upload le(s) paquet(s) vers un snapshot dédié aux tests

# Import libraries
import io
import os
import sys
import glob
import traceback

# Force UTF-8 output (minimal containers have no UTF-8 locale configured)
if (sys.stdout.encoding or '').lower().replace('-', '') != 'utf8':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding = 'utf-8', line_buffering = True)

# Import classes
from src.controllers.Args import Args
from src.controllers.App.Color import Fore, Style

PYTHON_DIR    = os.path.dirname(os.path.abspath(__file__))
TEMPLATES_DIR = PYTHON_DIR + '/templates'
PACKAGES_DIR  = os.path.dirname(PYTHON_DIR) + '/packages'
DISABLED_DIR  = PACKAGES_DIR + '/disabled'

#-----------------------------------------------------------------------------------------------
#
#   Return the definition files to process
#
#-----------------------------------------------------------------------------------------------
def definitionFiles(names: list):
    # Default: every enabled package
    if not names:
        return sorted(glob.glob(PACKAGES_DIR + '/*.yml'))

    # Packages requested by name (disabled packages can be built explicitly)
    files = []

    for name in names:
        candidates = [directory + '/' + name + '.yml' for directory in [PACKAGES_DIR, DISABLED_DIR]]
        found      = [candidate for candidate in candidates if os.path.isfile(candidate)]

        if not found:
            raise Exception('unknown package: ' + name)

        files.append(found[0])

    return files


#-----------------------------------------------------------------------------------------------
#
#   Print an error
#
#-----------------------------------------------------------------------------------------------
def printError(error: Exception, debug: bool):
    print(Fore.YELLOW + 'Error: ' + str(error) + Style.RESET_ALL)

    if debug:
        print('\nStack trace:\n' + traceback.format_exc())


#-----------------------------------------------------------------------------------------------
#
#   Validate every package definition (enabled and disabled)
#
#-----------------------------------------------------------------------------------------------
def check(args: Args):
    from src.controllers.Package.Definition import Definition

    errors = 0

    print('Checking package definitions:')

    for file in sorted(glob.glob(PACKAGES_DIR + '/*.yml')) + sorted(glob.glob(DISABLED_DIR + '/*.yml')):
        print(' ▪ ' + os.path.relpath(file, PACKAGES_DIR) + ':', end = ' ')

        try:
            Definition(file)
            print(Fore.GREEN + 'Done' + Style.RESET_ALL)
        except Exception as e:
            printError(e, args.debug)
            errors += 1

    return 1 if errors > 0 else 0


#-----------------------------------------------------------------------------------------------
#
#   Build the packages for the current system
#
#-----------------------------------------------------------------------------------------------
def build(args: Args):
    from src.controllers.System import System
    from src.controllers.Package.Package import Package

    from src.controllers.Summary import Summary

    system  = System()
    results = []

    # Collapse the log of each package in GitHub Actions
    groups = os.environ.get('GITHUB_ACTIONS', '') == 'true'

    print('Distribution: ' + Fore.GREEN + system.prettyName + Style.RESET_ALL)
    print('Target: ' + Fore.GREEN + system.target + Style.RESET_ALL + ' (' + system.format + ' packages, selectors: ' + ', '.join(system.selectors()) + ')')
    print('Architecture: ' + Fore.GREEN + system.arch + Style.RESET_ALL)

    for file in definitionFiles(args.packages):
        name   = os.path.basename(file)[:-len('.yml')]
        result = {'name': name, 'status': 'failed', 'version': None, 'repository': None, 'error': None}

        if groups:
            print('::group::' + name)

        print('\nProcessing ' + Fore.GREEN + name + Style.RESET_ALL)

        try:
            package = Package(file, PACKAGES_DIR, TEMPLATES_DIR, system, args.output, args.workdir, args.archOnly, args.debug)

            if package.build() is None:
                result['status'] = 'ignored'
            else:
                result['status']     = 'built'
                result['version']    = package.version
                result['repository'] = package.repository

            if groups:
                print('::endgroup::')

        except Exception as e:
            # Keep the error visible outside of the collapsed log
            if groups:
                print('\n::endgroup::')
                print(Fore.YELLOW + name + ' failed' + Style.RESET_ALL)

            printError(e, args.debug)
            result['error'] = str(e)

        results.append(result)

    built   = [result['name'] for result in results if result['status'] == 'built']
    ignored = [result['name'] for result in results if result['status'] == 'ignored']
    failed  = [result['name'] for result in results if result['status'] == 'failed']

    print('\nBuilt: ' + (', '.join(built) or 'none'))

    if ignored:
        print('Ignored: ' + ', '.join(ignored))

    if failed:
        print(Fore.YELLOW + 'Failed: ' + ', '.join(failed) + Style.RESET_ALL)

    if args.results is not None:
        Summary.writeResults(args.results, system, results)

    return 1 if failed else 0


#-----------------------------------------------------------------------------------------------
#
#   Test the installation of the built packages on the current system
#
#-----------------------------------------------------------------------------------------------
def test(args: Args):
    from src.controllers.System import System
    from src.controllers.Test import Test
    from src.controllers.Summary import Summary

    system  = System()
    tester  = Test(args.input, [PACKAGES_DIR, DISABLED_DIR], system, args.packages, args.workdir, args.debug)
    results = []

    # Collapse the log of each package in GitHub Actions
    groups = os.environ.get('GITHUB_ACTIONS', '') == 'true'

    print('Distribution: ' + Fore.GREEN + system.prettyName + Style.RESET_ALL)
    print('Target: ' + Fore.GREEN + system.target + Style.RESET_ALL + ' (' + system.format + ' packages, selectors: ' + ', '.join(system.selectors()) + ')')
    print('Architecture: ' + Fore.GREEN + system.arch + Style.RESET_ALL)
    print('Systemd: ' + (Fore.GREEN + 'running' if os.path.isdir('/run/systemd/system') else Fore.YELLOW + 'not running (units not checked)') + Style.RESET_ALL)

    for manifest, package, definition in tester.select():
        name   = manifest['name']
        result = {'name': name, 'status': 'failed', 'version': manifest['version'], 'file': manifest['file'],
                  'build_target': manifest['target'], 'build_arch': manifest['arch'], 'error': None}

        if groups:
            print('::group::' + name + ' (built on ' + manifest['target'] + ')')

        print('\nTesting ' + Fore.GREEN + name + Style.RESET_ALL + ' ' + manifest['version'] + ' (built on ' + manifest['target'] + ' ' + manifest['arch'] + ')')

        try:
            tester.test(manifest, package, definition)
            result['status'] = 'passed'

            if groups:
                print('::endgroup::')

        except Exception as e:
            # Keep the error visible outside of the collapsed log
            if groups:
                print('\n::endgroup::')
                print(Fore.YELLOW + name + ' failed' + Style.RESET_ALL)

            printError(e, args.debug)
            result['error'] = str(e)

        results.append(result)

    passed = [result['name'] + ' (' + result['build_target'] + ')' for result in results if result['status'] == 'passed']
    failed = [result['name'] + ' (' + result['build_target'] + ')' for result in results if result['status'] == 'failed']

    print('\nPassed: ' + (', '.join(passed) or 'none'))

    if failed:
        print(Fore.YELLOW + 'Failed: ' + ', '.join(failed) + Style.RESET_ALL)

    if args.results is not None:
        Summary.writeResults(args.results, system, results)

    return 1 if failed else 0


#-----------------------------------------------------------------------------------------------
#
#   Upload the built packages
#
#-----------------------------------------------------------------------------------------------
def upload(args: Args):
    from src.controllers.Upload import Upload

    return Upload(args.input, args.url, args.tests, args.debug).run()


#-----------------------------------------------------------------------------------------------
#
#   Summarize the build results of every system
#
#-----------------------------------------------------------------------------------------------
def summary(args: Args):
    from src.controllers.Summary import Summary

    return Summary(args.input, args.title, args.tests).run()


args     = Args()
exitCode = 0

print('\nThe Package Factory\n')

try:
    args.parse()

    if args.command == 'check':
        exitCode = check(args)
    elif args.command == 'build':
        exitCode = build(args)
    elif args.command == 'test':
        exitCode = test(args)
    elif args.command == 'upload':
        exitCode = upload(args)
    elif args.command == 'summary':
        exitCode = summary(args)

except Exception as e:
    printError(e, getattr(args, 'debug', False))
    exitCode = 1

sys.exit(exitCode)
