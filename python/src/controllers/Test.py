# coding: utf-8

# Import libraries
import os
import glob
import json
import shutil
import subprocess

# Import classes
from src.controllers.App.Color import Fore, Style
from src.controllers.App.Utils import Utils
from src.controllers.Package.Definition import Definition

class Test:
    #-----------------------------------------------------------------------------------------------
    #
    #   Installation tests of the built packages on the current system (disposable container with
    #   systemd running only): every package that will be published for this system is installed,
    #   its test commands are run, then it is purged
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, inputDir: str, definitionDirs: list, system, names: list, workDir: str, debug: bool):
        self.inputDir       = inputDir
        self.definitionDirs = definitionDirs
        self.system         = system
        self.names          = names
        self.workDir        = os.path.abspath(workDir)
        self.debug          = debug
        self.utils          = Utils()
        self.definitions    = {}


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the packages to test on this system: list of (manifest, package path, definition)
    #
    #   A package is tested on the systems matching its 'tests.targets' selectors, by default on the
    #   system where it was built and on every system that resolves to the same repository (common
    #   repositories such as 'deb: <id>' are tested on every deb target)
    #
    #-----------------------------------------------------------------------------------------------
    def select(self):
        selected  = []
        manifests = sorted(glob.glob(os.path.join(self.inputDir, '**', '*.json'), recursive = True))
        selectors = self.system.selectors()

        for manifestFile in manifests:
            try:
                with open(manifestFile, encoding = 'utf-8') as file:
                    manifest = json.load(file)

                package = os.path.join(os.path.dirname(manifestFile), manifest['file'])
            except Exception as e:
                raise Exception('invalid manifest ' + manifestFile + ': ' + str(e))

            if self.names and manifest['name'] not in self.names:
                continue

            if manifest['format'] != self.system.format or manifest['arch'] not in [self.system.arch, 'noarch']:
                continue

            definition = self.definition(manifest['name'])
            targets    = definition.definition.get('tests', {}).get('targets')

            if targets is not None:
                tested = bool(set(targets) & set(selectors))
            else:
                repository = definition.resolve(selectors)[1]
                tested     = manifest['target'] == self.system.target or (manifest['repository'] is not None and manifest['repository'] == repository)

            if tested:
                selected.append((manifest, package, definition))

        return selected


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the definition of a package (enabled or disabled)
    #
    #-----------------------------------------------------------------------------------------------
    def definition(self, name: str):
        if name not in self.definitions:
            files = [directory + '/' + name + '.yml' for directory in self.definitionDirs if os.path.isfile(directory + '/' + name + '.yml')]

            if not files:
                raise Exception('no definition found for the built package ' + name)

            self.definitions[name] = Definition(files[0])

        return self.definitions[name]


    #-----------------------------------------------------------------------------------------------
    #
    #   Test a package, raise an exception on failure
    #
    #-----------------------------------------------------------------------------------------------
    def test(self, manifest: dict, package: str, definition: Definition):
        resolved    = definition.resolve(self.system.selectors())[0]
        packageName = self.packageName(package)
        systemd     = os.path.isdir('/run/systemd/system')

        if not os.path.isfile(package):
            raise Exception('package file not found: ' + package)

        try:
            # Install (dependencies resolved from the distribution repositories)
            print(' ▪ Installing ' + os.path.basename(package) + ' (built on ' + manifest['target'] + '):', end = ' ')
            self.system.installPackages([os.path.abspath(package)])
            print(Fore.GREEN + 'Done' + Style.RESET_ALL)

            # Units enabled by the maintainer scripts
            units = [unit['name'] for unit in resolved.get('systemd_units', []) if isinstance(unit, dict) and unit.get('enable', False)]

            if units and systemd:
                print(' ▪ Checking enabled systemd units (' + ', '.join(units) + '):', end = ' ')

                for unit in units:
                    returnCode, output = self.utils.run(['systemctl', 'is-enabled', unit])

                    if returnCode != 0:
                        raise Exception('systemd unit ' + unit + ' is not enabled after installation: ' + output.strip())

                print(Fore.GREEN + 'Done' + Style.RESET_ALL)
            elif units:
                print(' ▪ ' + Fore.YELLOW + 'Skipped' + Style.RESET_ALL + ': systemd units not checked (systemd is not running)')

            # Test commands of the definition
            if 'cmds' in resolved.get('tests', {}):
                print(' ▪ Running test commands:', end = ' ')
                output = self.runScript(resolved['tests']['cmds'], manifest, packageName)
                print(Fore.GREEN + 'Done' + Style.RESET_ALL)

                if self.debug and output.strip() != '':
                    print(output.rstrip())

            # Removal (maintainer scripts and unused dependencies)
            print(' ▪ Removing package:', end = ' ')
            self.remove(packageName)
            print(Fore.GREEN + 'Done' + Style.RESET_ALL)

        except Exception:
            # Leave a clean system for the next packages (best effort)
            self.remove(packageName, force = True)
            raise


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the name of the package contained in a package file
    #
    #-----------------------------------------------------------------------------------------------
    def packageName(self, package: str):
        if self.system.format == 'deb':
            command = ['dpkg-deb', '--field', package, 'Package']
        else:
            command = ['rpm', '-q', '--queryformat', '%{NAME}', '-p', package]

        return self.utils.runOrFail(command).strip()


    #-----------------------------------------------------------------------------------------------
    #
    #   Purge a package and the dependencies installed with it, then check that it is not installed
    #   anymore (force: ignore the errors, used to clean up after a failed test)
    #
    #-----------------------------------------------------------------------------------------------
    def remove(self, packageName: str, force: bool = False):
        env = dict(os.environ)

        if self.system.format == 'deb':
            env['DEBIAN_FRONTEND'] = 'noninteractive'
            command = ['apt-get', 'purge', '-q', '-y', '--autoremove', packageName]
            check   = ['dpkg-query', '--show', '--showformat', '${db:Status-Status}', packageName]
        else:
            command = ['dnf', 'remove', '-q', '-y', packageName]
            check   = ['rpm', '-q', packageName]

        if force:
            self.utils.run(command, env = env)
            return

        self.utils.runOrFail(command, env = env)

        returnCode, output = self.utils.run(check)

        # dpkg-query: unknown package, or status 'not-installed' (rpm -q: exit code 1)
        if returnCode == 0 and output.strip() not in ['', 'not-installed']:
            raise Exception('package ' + packageName + ' is still installed after its removal: ' + output.strip())


    #-----------------------------------------------------------------------------------------------
    #
    #   Run the test commands with bash (errexit and pipefail enabled) in an empty directory,
    #   return their output
    #
    #-----------------------------------------------------------------------------------------------
    def runScript(self, commands: str, manifest: dict, packageName: str):
        testDir = self.workDir + '/' + manifest['name']
        script  = self.workDir + '/' + manifest['name'] + '-test.sh'

        try:
            shutil.rmtree(testDir, ignore_errors = True)
            os.makedirs(testDir)

            with open(script, 'w', encoding = 'utf-8') as file:
                file.write('set -eo pipefail\n')
                file.write(commands.rstrip('\n') + '\n')
        except Exception as e:
            raise Exception('could not prepare the test directory: ' + str(e))

        env = dict(os.environ)
        env.pop('REPO_UPLOAD_API_KEY', None)
        env.update(self.system.environment())
        env.update({
            'PKG_NAME':     packageName,
            'PKG_VERSION':  manifest['version'],
            'PKG_FILE':     manifest['file'],
            'BUILD_TARGET': manifest['target'],
        })

        result = subprocess.run(['/bin/bash', script], cwd = testDir, env = env, stdout = subprocess.PIPE, stderr = subprocess.STDOUT)
        output = result.stdout.decode('utf-8', 'replace')

        if result.returncode != 0:
            raise Exception('test commands failed (exit code ' + str(result.returncode) + '):\n' + output.rstrip())

        return output
