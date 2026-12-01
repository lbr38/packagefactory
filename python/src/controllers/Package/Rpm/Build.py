# coding: utf-8

# Import libraries
import os
import re
import glob
import shutil

# Import classes
from src.controllers.App.Utils import Utils
from src.controllers.Package.Definition import Definition

class Build():
    # Package relationships: definition key => spec tag
    RELATIONS = [
        ('dependencies', 'Requires'),
        ('recommends',   'Recommends'),
        ('suggests',     'Suggests'),
        ('conflicts',    'Conflicts'),
        ('provides',     'Provides'),
        ('obsoletes',    'Obsoletes'),
    ]

    # Characters that cannot be used in file names listed in a spec file (glob patterns, quoting)
    UNSUPPORTED_CHARACTERS = '"\\*?[]{}\n'

    #-------------------------------------------------------------------------------------------------------------------
    #
    #   RPM package builder (the package content is staged by the Package class)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def __init__(self, package):
        self.package    = package
        self.definition = package.definition
        self.utils      = Utils()
        self.topDir     = package.workDir + '/rpmbuild'
        self.arch       = 'noarch' if package.noarch else package.system.rpmArch


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Build RPM package, return its path
    #
    #-------------------------------------------------------------------------------------------------------------------
    def build(self):
        specFile = self.topDir + '/SPECS/' + self.package.name + '.spec'

        try:
            for directory in ['BUILD', 'BUILDROOT', 'RPMS', 'SOURCES', 'SPECS', 'SRPMS', 'tmp']:
                os.makedirs(self.topDir + '/' + directory, exist_ok = True)

            with open(specFile, 'w', encoding = 'utf-8') as file:
                file.write(self.spec())

        except Exception as e:
            raise Exception('package build preparation failed: ' + str(e))

        # Build the package
        command = ['rpmbuild', '-bb', '--define', '_topdir ' + self.topDir, '--define', '_tmppath ' + self.topDir + '/tmp']

        if not self.package.noarch:
            command += ['--target', self.arch]

        self.utils.runOrFail(command + [specFile])

        # Move the package to the output directory
        packages = glob.glob(self.topDir + '/RPMS/*/*.rpm')

        if len(packages) != 1:
            raise Exception('expected one package in ' + self.topDir + '/RPMS, found ' + str(len(packages)))

        path = self.package.outputDir + '/' + os.path.basename(packages[0])
        shutil.move(packages[0], path)

        return path


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the spec file content
    #
    #-------------------------------------------------------------------------------------------------------------------
    def spec(self):
        try:
            with open(self.package.templatesDir + '/rpm/spec', encoding = 'utf-8') as file:
                template = file.read()
        except Exception as e:
            raise Exception('could not read spec template: ' + str(e))

        rpm = self.definition.get('rpm', {})

        # Package relationships
        relations = []

        for key, tag in self.RELATIONS:
            for relation in rpm.get(key, []):
                relations.append(tag + ': ' + relation.strip())

        if self.definition.get('users'):
            relations.append('Requires(pre): shadow-utils')

        # Scriptlets
        scriptlets = []

        for name, content in self.package.scripts.rpm().items():
            scriptlets.append('%' + name + '\n' + self.escape(content))

        values = {
            'NAME':        self.package.name,
            'VERSION':     self.package.version,
            'RELEASE':     str(self.package.release),
            'SUMMARY':     self.escape(self.definition['description'].strip()),
            'LICENSE':     self.escape(self.definition['license'].strip()),
            'URL':         self.escape(self.definition['url'].strip()),
            'PACKAGER':    self.escape(self.definition['maintainer'].strip()),
            'AUTOREQPROV': 'yes' if rpm.get('autoreqprov', False) else 'no',
            'BUILDARCH':   'BuildArch:      noarch' if self.package.noarch else '',
            'RELATIONS':   self.escape('\n'.join(relations)),
            'DESCRIPTION': self.escape(self.definition.get('long_description', self.definition['description']).strip()),
            'ROOT':        self.package.rootDir,
            'SCRIPTLETS':  '\n'.join(scriptlets),
            'FILES':       '\n'.join(self.files()),
        }

        # Single pass replacement: inserted values are not processed again
        return re.sub(r'__([A-Z]+)__', lambda match: values[match.group(1)], template)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the %files entries
    #
    #-------------------------------------------------------------------------------------------------------------------
    def files(self):
        lines = []

        for path in self.package.listRoot():
            fullPath = self.package.rootDir + path

            for character in self.UNSUPPORTED_CHARACTERS:
                if character in path:
                    raise Exception('unsupported character ' + repr(character) + ' in file name ' + repr(path))

            owner, group = self.package.ownerOf(path)
            entry        = '%attr(-,' + owner + ',' + group + ') '
            quotedPath   = '"' + self.escape(path) + '"'

            if os.path.isdir(fullPath) and not os.path.islink(fullPath):
                # System directories are owned by the distribution packages
                if path in Definition.SYSTEM_DIRECTORIES and path not in self.package.declaredDirectories:
                    continue

                lines.append('%dir ' + entry + quotedPath)
            elif path in self.package.configFiles:
                lines.append(entry + '%config(noreplace) ' + quotedPath)
            else:
                lines.append(entry + quotedPath)

        return lines


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Escape the rpm macros
    #
    #-------------------------------------------------------------------------------------------------------------------
    def escape(self, value: str):
        return value.replace('%', '%%')
