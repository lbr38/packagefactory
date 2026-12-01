# coding: utf-8

# Import libraries
import os
import hashlib

# Import classes
from src.controllers.App.Utils import Utils

class Build():
    # Package relationships: definition key => control field
    RELATIONS = [
        ('dependencies', 'Depends'),
        ('recommends',   'Recommends'),
        ('suggests',     'Suggests'),
        ('conflicts',    'Conflicts'),
        ('provides',     'Provides'),
        ('replaces',     'Replaces'),
    ]

    #-------------------------------------------------------------------------------------------------------------------
    #
    #   DEB package builder (the package content is staged by the Package class)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def __init__(self, package):
        self.package    = package
        self.definition = package.definition
        self.utils      = Utils()
        self.root       = package.rootDir
        self.controlDir = self.root + '/DEBIAN'
        self.arch       = 'all' if package.noarch else package.system.debArch
        self.version    = package.version + '-' + str(package.release)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Build DEB package, return its path
    #
    #-------------------------------------------------------------------------------------------------------------------
    def build(self):
        try:
            if os.path.exists(self.controlDir):
                raise Exception('the /DEBIAN directory is reserved for the package metadata')

            os.mkdir(self.controlDir)
            os.chmod(self.controlDir, 0o755)

            self.writeFile('control', self.control())

            if self.package.configFiles:
                self.writeFile('conffiles', '\n'.join(self.package.configFiles) + '\n')

            md5sums = self.md5sums()

            if md5sums != '':
                self.writeFile('md5sums', md5sums)

            for name, content in self.package.scripts.deb().items():
                self.writeFile(name, content, 0o755)

        except Exception as e:
            raise Exception('package build preparation failed: ' + str(e))

        # Build the package (files are owned by root, ownership of other users is set by postinst)
        path = self.package.outputDir + '/' + self.package.name + '_' + self.version + '_' + self.arch + '.deb'

        self.utils.runOrFail(['dpkg-deb', '--root-owner-group', '-Zxz', '--build', self.root, path])

        return path


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Write a file in the DEBIAN directory
    #
    #-------------------------------------------------------------------------------------------------------------------
    def writeFile(self, name: str, content: str, mode: int = 0o644):
        path = self.controlDir + '/' + name

        with open(path, 'w', encoding = 'utf-8') as file:
            file.write(content)

        os.chmod(path, mode)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the control file content
    #
    #-------------------------------------------------------------------------------------------------------------------
    def control(self):
        deb   = self.definition.get('deb', {})
        lines = [
            'Package: ' + self.package.name,
            'Version: ' + self.version,
            'Architecture: ' + self.arch,
            'Maintainer: ' + self.definition['maintainer'].strip(),
            'Installed-Size: ' + str(self.installedSize()),
        ]

        for key, field in self.RELATIONS:
            if deb.get(key):
                lines.append(field + ': ' + ', '.join([relation.strip() for relation in deb[key]]))

        lines += [
            'Section: ' + deb.get('section', 'misc').strip(),
            'Priority: ' + deb.get('priority', 'optional').strip(),
            'Homepage: ' + self.definition['url'].strip(),
            'Description: ' + self.definition['description'].strip(),
        ]

        # Extended description: each line starts with a space, empty lines are replaced by ' .'
        for line in self.definition.get('long_description', '').strip('\n').split('\n'):
            if line.strip() == '':
                if self.definition.get('long_description', '').strip() != '':
                    lines.append(' .')
            else:
                lines.append(' ' + line.rstrip())

        return '\n'.join(lines) + '\n'


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the installed size in KiB
    #
    #-------------------------------------------------------------------------------------------------------------------
    def installedSize(self):
        size = 0

        for path in self.package.listRoot():
            fullPath = self.root + path

            if os.path.isfile(fullPath) and not os.path.islink(fullPath):
                size += (os.path.getsize(fullPath) + 1023) // 1024
            else:
                size += 1

        return size


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the md5sums file content (configuration files excluded, as dpkg tracks them separately)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def md5sums(self):
        lines = []

        for path in self.package.listRoot():
            fullPath = self.root + path

            if not os.path.isfile(fullPath) or os.path.islink(fullPath) or path in self.package.configFiles:
                continue

            md5 = hashlib.md5()

            with open(fullPath, 'rb') as file:
                for chunk in iter(lambda: file.read(1048576), b''):
                    md5.update(chunk)

            lines.append(md5.hexdigest() + '  ' + path[1:])

        return '\n'.join(lines) + ('\n' if lines else '')
