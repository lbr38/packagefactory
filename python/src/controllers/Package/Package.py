# coding: utf-8

# Import libraries
import os
import re
import glob
import json
import shlex
import shutil
import posixpath
import subprocess

# Import classes
from src.controllers.App.Color import Fore, Style
from src.controllers.App.Utils import Utils
from src.controllers.System import System
from src.controllers.Package.Definition import Definition
from src.controllers.Package.Scripts import Scripts
from src.controllers.Package.Crawler import Crawler
from src.controllers.Package.Deb.Build import Build as DebBuild
from src.controllers.Package.Rpm.Build import Build as RpmBuild

class Package:
    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Package builder: runs the build commands of a definition, stages the package files in a root
    #   directory, then builds the deb or rpm package from it
    #
    #   Work directory layout (<workdir>/<name>):
    #     build/     BUILD_DIR, current directory of the build commands
    #     root/      PKG_ROOT, the package content (files are installed at the same path on the target)
    #     rpmbuild/  rpmbuild top directory
    #
    #-------------------------------------------------------------------------------------------------------------------
    def __init__(self, definitionFile: str, packagesDir: str, templatesDir: str, system: System, outputDir: str, workDir: str, archOnly: bool, debug: bool):
        self.definitionFile = definitionFile
        self.name           = os.path.basename(definitionFile)[:-len('.yml')]
        self.templatesDir   = templatesDir
        self.system         = system
        self.outputDir      = os.path.abspath(outputDir)
        self.archOnly       = archOnly
        self.debug          = debug
        self.utils          = Utils()
        self.workDir        = os.path.abspath(workDir) + '/' + self.name
        self.buildDir       = self.workDir + '/build'
        self.rootDir        = self.workDir + '/root'
        self.versionFile    = self.workDir + '/version'
        self.filesDir       = packagesDir + '/' + self.name + '/files'

        # The work directory path is used in scripts and in the rpm spec file
        if re.fullmatch(r'[A-Za-z0-9/._+-]+', self.workDir) is None:
            raise Exception('invalid work directory path (allowed characters: letters, digits, / . _ + -): ' + self.workDir)

        # Staging results
        self.declaredDirectories = set()
        self.explicitModes       = set()
        self.owners              = {}
        self.trees               = {}
        self.configFiles         = []
        self.scripts             = None


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Build the package, return its path (None if the package is not built on this system)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def build(self):
        # Read the definition, with the overrides matching this system
        print(' ▪ Checking definition:', end=' ')
        self.definition, self.repository = Definition(self.definitionFile).resolve(self.system.selectors())
        self.release = self.definition.get('release', 1)
        print(Fore.GREEN + 'Done' + Style.RESET_ALL)

        # Check that the package is built for this target
        targets = self.definition.get('targets')

        if targets is not None and not set(targets) & set(self.system.selectors()):
            print(' ▪ ' + Fore.YELLOW + 'Ignored' + Style.RESET_ALL + ': not built for ' + self.system.target + ' (targets: ' + ', '.join(targets) + ')')
            return None

        # Check that the package is built on this architecture
        architectures = self.definition.get('architectures', 'any')
        self.noarch   = architectures == 'all'

        if self.noarch and self.archOnly:
            print(' ▪ ' + Fore.YELLOW + 'Ignored' + Style.RESET_ALL + ': architecture independent package (built on the main architecture only)')
            return None

        if isinstance(architectures, list) and self.system.arch not in [System.canonicalArchitecture(arch) for arch in architectures]:
            print(' ▪ ' + Fore.YELLOW + 'Ignored' + Style.RESET_ALL + ': not available for the ' + self.system.arch + ' architecture')
            return None

        print(' ▪ Preparing build directories:', end=' ')
        self.prepareDirectories()
        print(Fore.GREEN + 'Done' + Style.RESET_ALL)

        # Upstream packages: retrieved and uploaded as is
        if 'crawler' in self.definition:
            return self.crawl()

        # Install build dependencies
        dependencies = self.definition['build'].get('dependencies', {}).get(self.system.format, [])

        if dependencies:
            print(' ▪ Installing build dependencies (' + ', '.join(dependencies) + '):', end=' ')
            self.system.installPackages(dependencies)
            print(Fore.GREEN + 'Done' + Style.RESET_ALL)

        # Run build commands
        print(' ▪ Running build commands:', end=' ')
        output = self.runScript('build', self.definition['build']['cmds'])
        print(Fore.GREEN + 'Done' + Style.RESET_ALL)

        if self.debug and output.strip() != '':
            print(output.rstrip())

        # Retrieve version
        print(' ▪ Retrieving package version:', end=' ')
        self.retrieveVersion()

        if self.version != self.upstreamVersion:
            print(Fore.GREEN + 'Done (version: ' + self.version + ', normalized from ' + self.upstreamVersion + ')' + Style.RESET_ALL)
        else:
            print(Fore.GREEN + 'Done (version: ' + self.version + ')' + Style.RESET_ALL)

        # Stage package files
        print(' ▪ Staging package files:', end=' ')
        self.stage()
        print(Fore.GREEN + 'Done' + Style.RESET_ALL)

        # Build deb/rpm package
        print(' ▪ Building ' + self.system.format + ' package for ' + self.system.target + ' (' + ('noarch' if self.noarch else self.system.arch) + '):', end=' ')
        self.scripts = Scripts(self.definition, self.ownership(), self.configFiles)

        if self.system.format == 'deb':
            path = DebBuild(self).build()
        else:
            path = RpmBuild(self).build()

        self.writeManifest(path)
        print(Fore.GREEN + 'Done' + Style.RESET_ALL)
        print(' ▪ Package built: ' + Fore.GREEN + path + Style.RESET_ALL)

        self.printRepository()

        return path


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Retrieve the upstream packages of this format and architecture (architecture independent
    #   packages are kept on the main architecture only), return the path of the first one (None if
    #   none is available for this architecture)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def crawl(self):
        print(' ▪ Retrieving upstream packages:', end=' ')
        files = Crawler(self.definition['crawler'], self.system.format).download(self.workDir + '/download')
        print(Fore.GREEN + 'Done (' + ', '.join(os.path.basename(file) for file in files) + ')' + Style.RESET_ALL)

        systemArch = self.system.debArch if self.system.format == 'deb' else self.system.rpmArch
        noarch     = 'all' if self.system.format == 'deb' else 'noarch'
        paths      = []

        for file in files:
            fields = Crawler.packageFields(file, self.system.format)

            if fields['arch'] not in [systemArch, noarch] or (fields['arch'] == noarch and self.archOnly):
                continue

            path = os.path.join(self.outputDir, os.path.basename(file))
            shutil.move(file, path)

            self.version         = fields['version']
            self.release         = fields['release']
            self.upstreamVersion = fields['upstream_version']
            self.noarch          = fields['arch'] == noarch
            self.writeManifest(path)

            print(' ▪ Package retrieved: ' + Fore.GREEN + path + Style.RESET_ALL + ' (version: ' + fields['version'] + ', architecture: ' + fields['arch'] + ')')
            paths.append(path)

        if not paths:
            print(' ▪ ' + Fore.YELLOW + 'Ignored' + Style.RESET_ALL + ': no upstream package for the ' + systemArch + ' architecture' + (' (architecture independent packages are kept on the main architecture only)' if self.archOnly else ''))
            return None

        self.printRepository()

        return paths[0]


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Print the upload repository of the package
    #
    #-------------------------------------------------------------------------------------------------------------------
    def printRepository(self):
        if self.repository is not None:
            print(' ▪ Upload repository: ' + 'local repository #' + str(self.repository['id']) + ', snapshot #' + str(self.repository['snapshot']))
        else:
            print(' ▪ Upload repository: ' + Fore.YELLOW + 'not configured for ' + self.system.target + ' (the package will not be uploaded)' + Style.RESET_ALL)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Create clean build directories
    #
    #-------------------------------------------------------------------------------------------------------------------
    def prepareDirectories(self):
        try:
            if os.path.exists(self.workDir):
                shutil.rmtree(self.workDir)

            self.makeDirectories(self.buildDir)
            self.makeDirectories(self.rootDir)
            os.makedirs(self.outputDir, exist_ok = True)
        except Exception as e:
            raise Exception('could not prepare build directories: ' + str(e))


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Create a directory and its missing parents with mode 755
    #
    #-------------------------------------------------------------------------------------------------------------------
    def makeDirectories(self, path: str):
        if os.path.isdir(path):
            return

        parent = os.path.dirname(path)

        if parent != path:
            self.makeDirectories(parent)

        os.mkdir(path)
        os.chmod(path, 0o755)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the environment of the build commands
    #
    #-------------------------------------------------------------------------------------------------------------------
    def environment(self):
        env = dict(os.environ)

        # Never expose the upload API key to the build commands
        env.pop('REPO_UPLOAD_API_KEY', None)

        env.update(self.system.environment())
        env.update({
            'PKG_NAME':     self.name,
            'PKG_ROOT':     self.rootDir,
            'BUILD_DIR':    self.buildDir,
            'FILES_DIR':    self.filesDir,
            'VERSION_FILE': self.versionFile,
        })

        return env


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Run commands of the definition with bash (errexit and pipefail enabled, helpers loaded),
    #   return their output
    #
    #-------------------------------------------------------------------------------------------------------------------
    def runScript(self, name: str, commands: str, stdoutOnly: bool = False):
        script = self.workDir + '/' + name + '.sh'

        with open(script, 'w', encoding = 'utf-8') as file:
            file.write('source ' + shlex.quote(self.templatesDir + '/build-helpers.sh') + '\n')
            file.write('set -eo pipefail\n')
            file.write(commands.rstrip('\n') + '\n')

        result = subprocess.run(
            ['/bin/bash', script],
            cwd    = self.buildDir,
            env    = self.environment(),
            stdout = subprocess.PIPE,
            stderr = subprocess.PIPE if stdoutOnly else subprocess.STDOUT
        )

        output = result.stdout.decode('utf-8', 'replace')

        if result.returncode != 0:
            if stdoutOnly:
                output += result.stderr.decode('utf-8', 'replace')

            raise Exception(name + ' commands failed (exit code ' + str(result.returncode) + '):\n' + output.rstrip())

        return output


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Retrieve the package version (build.version_cmd output, or value given to set_version)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def retrieveVersion(self):
        if 'version_cmd' in self.definition['build']:
            version = self.runScript('version', self.definition['build']['version_cmd'], stdoutOnly = True).strip()
        elif os.path.isfile(self.versionFile):
            with open(self.versionFile, encoding = 'utf-8') as file:
                version = file.read().strip()
        else:
            raise Exception('package version not found: call set_version in build.cmds or define build.version_cmd')

        if version == '' or len(version.split()) != 1:
            raise Exception('invalid package version "' + version + '": the version command must print the version only')

        self.upstreamVersion = version
        self.version         = self.normalizeVersion(version)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return a version valid for both deb and rpm packages:
    #     v1.2.3 => 1.2.3, 1.2.3-rc1 => 1.2.3~rc1 (sorted before 1.2.3), 2024-01-15 => 2024.01.15
    #
    #-------------------------------------------------------------------------------------------------------------------
    def normalizeVersion(self, version: str):
        normalized = version

        if re.match(r'[vV][0-9]', normalized):
            normalized = normalized[1:]

        # Pre-release suffixes
        normalized = re.sub(r'-(?=[A-Za-z])', '~', normalized)

        # '-' is the deb revision separator and is forbidden in rpm versions, '_' is forbidden in deb versions
        normalized = normalized.replace('-', '.').replace('_', '.')

        if re.fullmatch(r'[0-9][A-Za-z0-9.+~]*', normalized) is None:
            raise Exception('invalid package version "' + version + '": it must start with a digit and contain only letters, digits and . + ~ - _')

        return normalized


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Stage the package content in the root directory
    #
    #-------------------------------------------------------------------------------------------------------------------
    def stage(self):
        try:
            if os.path.lexists(self.rootDir + '/DEBIAN'):
                raise Exception('/DEBIAN is reserved for the deb package metadata')

            # Directories
            for directory in self.definition.get('directories', []):
                path     = posixpath.normpath(directory['path'])
                fullPath = self.rootDir + path

                self.makeDirectories(fullPath)

                if 'mode' in directory:
                    os.chmod(fullPath, int(directory['mode'], 8))
                    self.explicitModes.add(path)

                self.declaredDirectories.add(path)
                self.owners[path] = (directory.get('owner', 'root'), directory.get('group', 'root'))

            # Files
            for file in self.definition.get('files', []):
                self.stageFile(file)

            # Directory modes again, in case a directory was copied over a declared directory
            for directory in self.definition.get('directories', []):
                if 'mode' in directory:
                    os.chmod(self.rootDir + posixpath.normpath(directory['path']), int(directory['mode'], 8))

            self.checkSymlinks()

            for path in self.listRoot():
                fullPath = self.rootDir + path

                if os.path.islink(fullPath) or path in self.explicitModes:
                    continue

                # Missing system directories were created with mode 755, make sure the build commands did not change it
                if path in Definition.SYSTEM_DIRECTORIES and os.path.isdir(fullPath):
                    os.chmod(fullPath, 0o755)
                    continue

                # Files are not writable by group and others, unless their mode is set in the definition
                mode = os.stat(fullPath).st_mode & 0o7777

                if mode & 0o022:
                    os.chmod(fullPath, mode & ~0o022)

            os.chmod(self.rootDir, 0o755)

            self.configFiles = sorted(set(self.configFiles))

        except Exception as e:
            raise Exception('could not stage package files: ' + str(e))


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Copy a file or a directory of the 'files' section in the root directory
    #
    #-------------------------------------------------------------------------------------------------------------------
    def stageFile(self, file: dict):
        if 'build_src' in file:
            sourceDir = self.buildDir
            source    = file['build_src']
        else:
            sourceDir = self.filesDir
            source    = file['files_src']

        # The source can be a glob pattern, it must match exactly one file or directory
        matches = sorted(glob.glob(sourceDir + '/' + source))

        if not matches:
            raise Exception(source + ' not found in ' + sourceDir)

        if len(matches) > 1:
            raise Exception(source + ' matches several files: ' + ', '.join([os.path.relpath(match, sourceDir) for match in matches]))

        sourcePath = os.path.realpath(matches[0])
        dest       = posixpath.normpath(file['dest'])
        destPath   = self.rootDir + dest
        isTree     = os.path.isdir(sourcePath)

        self.makeDirectories(os.path.dirname(destPath))

        if isTree:
            self.makeDirectories(destPath)
            self.utils.runOrFail(['cp', '-a', sourcePath + '/.', destPath + '/'])
        else:
            if os.path.isdir(destPath) and not os.path.islink(destPath):
                raise Exception('cannot copy ' + source + ' to ' + dest + ': a directory with this name already exists')

            self.utils.runOrFail(['cp', '-a', sourcePath, destPath])

        if 'mode' in file:
            os.chmod(destPath, int(file['mode'], 8))
            self.explicitModes.add(dest)

        # Owner (of the whole tree for a directory)
        owner = (file.get('owner', 'root'), file.get('group', 'root'))

        if isTree:
            self.trees[dest] = owner
        else:
            self.owners[dest] = owner

        # Configuration files: kept when modified on the target system (default: files under /etc)
        if file.get('config', dest.startswith('/etc/')):
            if isTree:
                for path in self.listRoot(dest):
                    if os.path.isfile(self.rootDir + path) and not os.path.islink(self.rootDir + path):
                        self.configFiles.append(path)
            elif os.path.isfile(destPath) and not os.path.islink(destPath):
                self.configFiles.append(dest)
            else:
                raise Exception(dest + ' is declared as a configuration file but is not a regular file')


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Fix the symbolic links pointing to the root directory (created by installers using PKG_ROOT
    #   as prefix), reject the ones pointing to the build directories
    #
    #-------------------------------------------------------------------------------------------------------------------
    def checkSymlinks(self):
        for path in self.listRoot():
            fullPath = self.rootDir + path

            if not os.path.islink(fullPath):
                continue

            target = os.readlink(fullPath)

            if target == self.rootDir or target.startswith(self.rootDir + '/'):
                os.remove(fullPath)
                os.symlink(target[len(self.rootDir):] or '/', fullPath)
            elif target == self.workDir or target.startswith(self.workDir + '/'):
                raise Exception('symbolic link ' + path + ' points to the build directory (' + target + ')')


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the sorted paths (as installed on the target) of the root directory content
    #
    #-------------------------------------------------------------------------------------------------------------------
    def listRoot(self, base: str = ''):
        paths = []

        for directory, directories, files in os.walk(self.rootDir + base):
            relative = directory[len(self.rootDir):]

            # Package metadata
            if relative == '':
                directories[:] = [name for name in directories if name != 'DEBIAN']

            for name in directories + files:
                paths.append(relative + '/' + name)

        return sorted(paths)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the (owner, group) of a path of the package
    #
    #-------------------------------------------------------------------------------------------------------------------
    def ownerOf(self, path: str):
        if path in self.owners:
            return self.owners[path]

        return self.treeOwnerOf(path, True)

    def treeOwnerOf(self, path: str, includeSelf: bool = False):
        best = None

        for tree, owner in self.trees.items():
            if (includeSelf and path == tree) or path.startswith(tree + '/'):
                if best is None or len(tree) > len(best[0]):
                    best = (tree, owner)

        return best[1] if best is not None else ('root', 'root')


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the ownership changes to apply after installation, ordered from the top directories:
    #   [(path, owner, group, recursive)]
    #
    #-------------------------------------------------------------------------------------------------------------------
    def ownership(self):
        entries = [(path, owner[0], owner[1], True) for path, owner in self.trees.items()]
        entries += [(path, owner[0], owner[1], False) for path, owner in self.owners.items()]
        entries.sort(key = lambda entry: (entry[0].count('/'), entry[0]))

        result = []

        for path, owner, group, recursive in entries:
            # root:root entries only matter inside a tree owned by another user
            if (owner, group) != ('root', 'root') or self.treeOwnerOf(path) != ('root', 'root'):
                result.append((path, owner, group, recursive))

        return result


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Write the package manifest (read by the upload command)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def writeManifest(self, path: str):
        manifest = {
            'name':             self.name,
            'version':          self.version,
            'release':          self.release,
            'upstream_version': self.upstreamVersion,
            'format':           self.system.format,
            'target':           self.system.target,
            'arch':             'noarch' if self.noarch else self.system.arch,
            'file':             os.path.basename(path),
            'repository':       self.repository,
        }

        try:
            with open(path + '.json', 'w', encoding = 'utf-8') as file:
                json.dump(manifest, file, indent = 4)
                file.write('\n')
        except Exception as e:
            raise Exception('could not write package manifest: ' + str(e))
