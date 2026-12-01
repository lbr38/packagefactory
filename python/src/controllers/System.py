# coding: utf-8

# Import libraries
import os
import shlex

# Import classes
from src.controllers.App.Utils import Utils

class System:
    # Supported architectures: canonical name (uname -m) => names used by deb, rpm and Go
    ARCHITECTURES = {
        'x86_64':  {'deb': 'amd64',   'rpm': 'x86_64',  'go': 'amd64'},
        'aarch64': {'deb': 'arm64',   'rpm': 'aarch64', 'go': 'arm64'},
        'armv7l':  {'deb': 'armhf',   'rpm': 'armv7hl', 'go': 'arm'},
        'i686':    {'deb': 'i386',    'rpm': 'i686',    'go': '386'},
        'ppc64le': {'deb': 'ppc64el', 'rpm': 'ppc64le', 'go': 'ppc64le'},
        's390x':   {'deb': 's390x',   'rpm': 's390x',   'go': 's390x'},
        'riscv64': {'deb': 'riscv64', 'rpm': 'riscv64', 'go': 'riscv64'},
    }

    # Other architecture names accepted in package definitions
    ARCHITECTURE_ALIASES = {
        'amd64':   'x86_64',
        'arm64':   'aarch64',
        'armhf':   'armv7l',
        'armv7':   'armv7l',
        'armv7hl': 'armv7l',
        'i386':    'i686',
        'ppc64el': 'ppc64le',
    }

    # Distributions of the Enterprise Linux family (target name: elX)
    EL_IDS = ['rhel', 'almalinux', 'rocky', 'centos', 'ol']

    def __init__(self):
        self.utils       = Utils()
        self.aptUpdated  = False
        self.osRelease   = self.readOsRelease()
        self.id          = self.osRelease.get('ID', '')
        self.idLike      = self.osRelease.get('ID_LIKE', '').split()
        self.versionId   = self.osRelease.get('VERSION_ID', '')
        self.codename    = self.osRelease.get('VERSION_CODENAME', '')
        self.prettyName  = self.osRelease.get('PRETTY_NAME', self.id)
        majorVersion     = self.versionId.split('.')[0]

        # Distribution family, target name and package format
        if self.id in ['debian', 'ubuntu']:
            self.family = self.id
            self.format = 'deb'
        elif self.id in self.EL_IDS or 'rhel' in self.idLike:
            self.family = 'el'
            self.format = 'rpm'
        elif self.id == 'fedora':
            self.family = 'fedora'
            self.format = 'rpm'
        elif 'debian' in self.idLike or 'ubuntu' in self.idLike:
            self.family = self.id
            self.format = 'deb'
        elif 'fedora' in self.idLike:
            self.family = self.id
            self.format = 'rpm'
        else:
            raise Exception('unsupported distribution: ' + self.prettyName)

        # Target name used in package definitions: debian12, ubuntu24.04, el9, fedora42...
        if self.family == 'ubuntu':
            self.target = 'ubuntu' + self.versionId
        elif majorVersion != '':
            self.target = self.family + majorVersion
        else:
            # Rolling releases (Debian testing/sid...)
            self.target = self.family + (self.codename if self.codename != '' else 'unknown')

        # Architecture of the system packages (more reliable than the kernel one in containers)
        self.arch     = self.detectArchitecture()
        self.debArch  = self.ARCHITECTURES[self.arch]['deb']
        self.rpmArch  = self.ARCHITECTURES[self.arch]['rpm']
        self.goArch   = self.ARCHITECTURES[self.arch]['go']


    #-----------------------------------------------------------------------------------------------
    #
    #   Read /etc/os-release
    #
    #-----------------------------------------------------------------------------------------------
    def readOsRelease(self):
        values = {}

        try:
            with open('/etc/os-release', encoding = 'utf-8') as file:
                for line in file:
                    line = line.strip()

                    if line == '' or line.startswith('#') or '=' not in line:
                        continue

                    key, value = line.split('=', 1)
                    parsed     = shlex.split(value)
                    values[key] = parsed[0] if parsed else ''
        except Exception as e:
            raise Exception('could not read /etc/os-release: ' + str(e))

        return values


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the canonical architecture name of the system packages
    #
    #-----------------------------------------------------------------------------------------------
    def detectArchitecture(self):
        if self.format == 'deb':
            command = ['dpkg', '--print-architecture']
        else:
            command = ['rpm', '--eval', '%{_arch}']

        arch = self.utils.runOrFail(command).strip()

        if arch in self.ARCHITECTURES:
            return arch

        for name, names in self.ARCHITECTURES.items():
            if arch in [names['deb'], names['rpm']]:
                return name

        raise Exception('unsupported architecture: ' + arch)


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the canonical name of an architecture written in a package definition (or None)
    #
    #-----------------------------------------------------------------------------------------------
    @staticmethod
    def canonicalArchitecture(name: str):
        if name in System.ARCHITECTURES:
            return name

        return System.ARCHITECTURE_ALIASES.get(name, None)


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the selectors matching this system, from the least to the most specific one
    #   (used for the 'overrides' and 'repositories' sections of the package definitions)
    #
    #-----------------------------------------------------------------------------------------------
    def selectors(self):
        selectors = []

        for selector in [self.format, self.family, self.target, self.codename]:
            if selector != '' and selector not in selectors:
                selectors.append(selector)

        return selectors


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the environment variables describing this system (exported to build commands)
    #
    #-----------------------------------------------------------------------------------------------
    def environment(self):
        return {
            'ARCH':            self.arch,
            'DEB_ARCH':        self.debArch,
            'RPM_ARCH':        self.rpmArch,
            'GO_ARCH':         self.goArch,
            'DISTRO_ID':       self.id,
            'DISTRO_FAMILY':   self.family,
            'DISTRO_VERSION':  self.versionId,
            'DISTRO_CODENAME': self.codename,
            'TARGET':          self.target,
            'PKG_FORMAT':      self.format,
        }


    #-----------------------------------------------------------------------------------------------
    #
    #   Install system packages (build dependencies)
    #
    #-----------------------------------------------------------------------------------------------
    def installPackages(self, packages: list):
        if not packages:
            return

        if os.geteuid() != 0:
            raise Exception('build dependencies can only be installed as root (run the build in a container)')

        if self.format == 'deb':
            env = dict(os.environ)
            env['DEBIAN_FRONTEND'] = 'noninteractive'

            # Package lists are retrieved once
            if not self.aptUpdated:
                self.utils.runOrFail(['apt-get', 'update', '-q'], env = env)
                self.aptUpdated = True

            self.utils.runOrFail(['apt-get', 'install', '-q', '-y', '--no-install-recommends'] + packages, env = env)
        else:
            self.utils.runOrFail(['dnf', 'install', '-q', '-y', '--setopt=install_weak_deps=False'] + packages)
