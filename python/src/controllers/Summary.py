# coding: utf-8

# Import libraries
import os
import re
import glob
import html
import json

# Import classes
from src.controllers.App.Color import Fore, Style

# Number of lines of an error message kept in the build results (beginning and end of the output)
ERROR_HEAD_LINES = 1
ERROR_TAIL_LINES = 40

class Summary:
    #-----------------------------------------------------------------------------------------------
    #
    #   Write the build results of the current system (read by the summary command)
    #
    #-----------------------------------------------------------------------------------------------
    @staticmethod
    def writeResults(path: str, system, packages: list):
        results = {
            'target':       system.target,
            'arch':         system.arch,
            'distribution': system.prettyName,
            'packages':     [],
        }

        for package in packages:
            package = dict(package)

            # Keep the error message short (the build output can be long)
            if package.get('error'):
                lines = package['error'].rstrip().splitlines()

                if len(lines) > ERROR_HEAD_LINES + ERROR_TAIL_LINES:
                    lines = lines[:ERROR_HEAD_LINES] + ['[...]'] + lines[-ERROR_TAIL_LINES:]

                package['error'] = '\n'.join(lines)

            results['packages'].append(package)

        try:
            directory = os.path.dirname(path)

            if directory != '':
                os.makedirs(directory, exist_ok = True)

            with open(path, 'w', encoding = 'utf-8') as file:
                json.dump(results, file, indent = 4)
                file.write('\n')
        except Exception as e:
            raise Exception('could not write build results: ' + str(e))


    #-----------------------------------------------------------------------------------------------
    #
    #   Summarize the build results of every system (one results file per build job)
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, inputDir: str, title: str, testsDir: str = None):
        self.inputDir = inputDir
        self.title    = title
        self.testsDir = testsDir


    #-----------------------------------------------------------------------------------------------
    #
    #   Print the summary, append it to the GitHub Actions job summary when available,
    #   return the exit code
    #
    #-----------------------------------------------------------------------------------------------
    def run(self):
        systems = self.readResults(self.inputDir)
        names   = sorted(set(package['name'] for system in systems for package in system['packages']))

        self.printResults('Build results:', systems)
        markdown = self.markdown(systems, names)

        # Installation tests (optional)
        if self.testsDir is not None:
            tests = self.readResults(self.testsDir, required = False)

            if tests:
                self.printResults('\nTest results:', tests)

            markdown += '\n' + self.testsMarkdown(tests)

        summaryFile = os.environ.get('GITHUB_STEP_SUMMARY', '')

        if summaryFile == '':
            print('\n' + markdown)
            return 0

        try:
            with open(summaryFile, 'a', encoding = 'utf-8') as file:
                file.write(markdown + '\n')
        except Exception as e:
            raise Exception('could not write the job summary: ' + str(e))

        print('\nSummary written to the workflow run summary')

        return 0


    #-----------------------------------------------------------------------------------------------
    #
    #   Print the result of each system
    #
    #-----------------------------------------------------------------------------------------------
    def printResults(self, title: str, systems: list):
        print(title)

        for system in systems:
            print(' ▪ ' + system['target'] + ' ' + system['arch'] + ':', end = ' ')

            failed = [self.label(package) for package in system['packages'] if package['status'] == 'failed']

            if system['error']:
                print(Fore.YELLOW + 'Error: ' + system['error'] + Style.RESET_ALL)
            elif failed:
                print(Fore.YELLOW + 'Failed: ' + ', '.join(failed) + Style.RESET_ALL)
            else:
                print(Fore.GREEN + 'Done' + Style.RESET_ALL)

    def label(self, package: dict):
        # Test results: package built on another target
        if package.get('build_target'):
            return package['name'] + ' (built on ' + package['build_target'] + ')'

        return package['name']


    #-----------------------------------------------------------------------------------------------
    #
    #   Read the results files of a directory, sorted by target and architecture
    #
    #-----------------------------------------------------------------------------------------------
    def readResults(self, directory: str, required: bool = True):
        systems = []
        files   = sorted(glob.glob(os.path.join(directory, '**', '*.json'), recursive = True))

        if not files and required:
            raise Exception('no build results found in ' + directory)

        for resultsFile in files:
            try:
                with open(resultsFile, encoding = 'utf-8') as file:
                    results = json.load(file)

                systems.append({
                    'target':   results['target'],
                    'arch':     results['arch'],
                    'error':    results.get('error'),
                    'packages': results.get('packages', []),
                })
            except Exception as e:
                raise Exception('invalid build results file ' + resultsFile + ': ' + str(e))

        # Natural sort: el8 before el10
        return sorted(systems, key = lambda system: (self.naturalKey(system['target']), system['arch']))

    def naturalKey(self, value: str):
        return [int(part) if part.isdigit() else part for part in re.split(r'(\d+)', value)]


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the summary in Markdown: one row per system, one column per package, then the errors
    #
    #-----------------------------------------------------------------------------------------------
    def markdown(self, systems: list, names: list):
        totals        = {'built': 0, 'ignored': 0, 'failed': 0}
        failures      = []
        rows          = []
        failedSystems = 0

        for system in systems:
            label    = system['target'] + ' ' + system['arch']
            packages = {package['name']: package for package in system['packages']}
            cells    = []
            failed   = 0

            for name in names:
                package = packages.get(name)

                if package is None:
                    cells.append('-')
                    continue

                totals[package['status']] += 1

                if package['status'] == 'built':
                    cells.append(self.escape(package['version']) + ('' if package['repository'] is not None else ' (no repository)'))
                elif package['status'] == 'ignored':
                    cells.append('ignored')
                else:
                    cells.append('**failed**')
                    failures.append((label + ': ' + name, package['error'] or 'unknown error'))
                    failed += 1

            if system['error']:
                result = '**job failed**'
                failures.append((label, system['error']))
            elif failed:
                result = '**' + str(failed) + ' failed**'
            else:
                result = 'OK'

            if system['error'] or failed:
                failedSystems += 1

            rows.append('| ' + ' | '.join([self.escape(system['target']), self.escape(system['arch']), result] + cells) + ' |')

        lines = [
            '### ' + self.escape(self.title),
            '',
            '**' + str(len(systems)) + ' builds: ' + str(len(systems) - failedSystems) + ' OK, ' + str(failedSystems) + ' failed**'
            + ' (packages: ' + ', '.join(str(count) + ' ' + status for status, count in totals.items()) + ')',
            '',
            '| ' + ' | '.join(['Target', 'Architecture', 'Result'] + [self.escape(name) for name in names]) + ' |',
            '|' + ' --- |' * (3 + len(names)),
        ] + rows

        return '\n'.join(lines + self.errorsMarkdown(failures)).rstrip() + '\n'

    #-----------------------------------------------------------------------------------------------
    #
    #   Return the test summary in Markdown: one row per system, one column per package (one result
    #   per tested package file), then the errors
    #
    #-----------------------------------------------------------------------------------------------
    def testsMarkdown(self, systems: list):
        lines = ['### Installation tests', '']

        if not systems:
            return '\n'.join(lines + ['No test results.']) + '\n'

        names         = sorted(set(package['name'] for system in systems for package in system['packages']))
        totals        = {'passed': 0, 'failed': 0}
        failures      = []
        rows          = []
        failedSystems = 0

        for system in systems:
            label  = system['target'] + ' ' + system['arch']
            cells  = []
            failed = 0

            for name in names:
                results = [package for package in system['packages'] if package['name'] == name]
                values  = []

                for package in results:
                    totals[package['status']] += 1
                    origin = '' if package['build_target'] == system['target'] else ' (' + self.escape(package['build_target']) + ')'

                    if package['status'] == 'passed':
                        values.append('passed' + origin)
                    else:
                        values.append('**failed**' + origin)
                        failures.append((label + ': ' + self.label(package), package['error'] or 'unknown error'))
                        failed += 1

                cells.append(', '.join(values) if values else '-')

            if system['error']:
                result = '**job failed**'
                failures.append((label, system['error']))
            elif failed:
                result = '**' + str(failed) + ' failed**'
            else:
                result = 'OK'

            if system['error'] or failed:
                failedSystems += 1

            rows.append('| ' + ' | '.join([self.escape(system['target']), self.escape(system['arch']), result] + cells) + ' |')

        lines += [
            '**' + str(len(systems)) + ' systems: ' + str(len(systems) - failedSystems) + ' OK, ' + str(failedSystems) + ' failed**'
            + ' (packages: ' + ', '.join(str(count) + ' ' + status for status, count in totals.items()) + ')',
            '',
            '| ' + ' | '.join(['Target', 'Architecture', 'Result'] + [self.escape(name) for name in names]) + ' |',
            '|' + ' --- |' * (3 + len(names)),
        ] + rows

        return '\n'.join(lines + self.errorsMarkdown(failures)).rstrip() + '\n'

    def errorsMarkdown(self, failures: list):
        if not failures:
            return []

        lines = ['', '#### Errors', '']

        for label, error in failures:
            errorLines = error.rstrip().splitlines() or ['unknown error']

            lines += [
                '<details><summary>' + html.escape(label + ': ' + errorLines[0].rstrip(' :')) + '</summary>',
                '',
                '<pre>' + html.escape('\n'.join(errorLines)) + '</pre>',
                '</details>',
                '',
            ]

        return lines

    def escape(self, value: str):
        return html.escape(str(value)).replace('|', '\\|')
