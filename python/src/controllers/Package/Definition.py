# coding: utf-8

# Import libraries
import os
import re
import copy
import posixpath
import yaml

# Import classes
from src.controllers.App.Utils import Utils
from src.controllers.System import System

class Definition:
    # Directories provided by the distributions: packages must not declare them, change their
    # attributes or own them (they are only created, with mode 755, when missing)
    SYSTEM_DIRECTORIES = set([
        '/', '/bin', '/boot', '/etc', '/home', '/lib', '/lib32', '/lib64', '/libx32', '/media', '/mnt',
        '/opt', '/root', '/run', '/sbin', '/srv', '/tmp', '/usr', '/var',
        '/etc/X11', '/etc/apt', '/etc/apt/sources.list.d', '/etc/bash_completion.d', '/etc/cron.d',
        '/etc/cron.daily', '/etc/cron.hourly', '/etc/cron.monthly', '/etc/cron.weekly', '/etc/default',
        '/etc/init.d', '/etc/ld.so.conf.d', '/etc/logrotate.d', '/etc/modprobe.d', '/etc/modules-load.d',
        '/etc/pam.d', '/etc/profile.d', '/etc/rsyslog.d', '/etc/security', '/etc/sudoers.d',
        '/etc/sysconfig', '/etc/sysctl.d', '/etc/systemd', '/etc/systemd/system', '/etc/tmpfiles.d',
        '/etc/udev', '/etc/udev/rules.d', '/etc/xdg', '/etc/xdg/autostart', '/etc/yum.repos.d',
        '/lib/systemd', '/lib/systemd/system', '/lib/udev', '/lib/udev/rules.d',
        '/usr/bin', '/usr/games', '/usr/include', '/usr/lib', '/usr/lib32', '/usr/lib64', '/usr/libexec',
        '/usr/sbin', '/usr/share', '/usr/src',
        '/usr/lib/aarch64-linux-gnu', '/usr/lib/arm-linux-gnueabihf', '/usr/lib/i386-linux-gnu',
        '/usr/lib/x86_64-linux-gnu', '/usr/lib/modules-load.d', '/usr/lib/python3',
        '/usr/lib/python3/dist-packages', '/usr/lib/sysctl.d', '/usr/lib/systemd', '/usr/lib/systemd/system',
        '/usr/lib/systemd/user', '/usr/lib/sysusers.d', '/usr/lib/tmpfiles.d', '/usr/lib/udev',
        '/usr/lib/udev/rules.d',
        '/usr/local', '/usr/local/bin', '/usr/local/etc', '/usr/local/include', '/usr/local/lib',
        '/usr/local/sbin', '/usr/local/share', '/usr/local/src',
        '/usr/share/applications', '/usr/share/bash-completion', '/usr/share/bash-completion/completions',
        '/usr/share/doc', '/usr/share/fish', '/usr/share/fish/vendor_completions.d', '/usr/share/icons',
        '/usr/share/icons/hicolor', '/usr/share/info', '/usr/share/licenses', '/usr/share/locale',
        '/usr/share/man', '/usr/share/man/man1', '/usr/share/man/man2', '/usr/share/man/man3',
        '/usr/share/man/man4', '/usr/share/man/man5', '/usr/share/man/man6', '/usr/share/man/man7',
        '/usr/share/man/man8', '/usr/share/man/man9', '/usr/share/metainfo', '/usr/share/mime',
        '/usr/share/pixmaps', '/usr/share/zsh', '/usr/share/zsh/site-functions',
        '/usr/share/zsh/vendor-completions',
        '/var/cache', '/var/lib', '/var/local', '/var/log', '/var/mail', '/var/opt', '/var/spool',
        '/var/tmp', '/var/www',
    ])

    # Allowed keys
    TOP_KEYS       = ['name', 'description', 'long_description', 'maintainer', 'url', 'license', 'release',
                      'architectures', 'targets', 'build', 'crawler', 'users', 'directories', 'files',
                      'systemd_units', 'scripts', 'deb', 'rpm', 'tests', 'overrides', 'repositories']
    REQUIRED_KEYS  = ['name', 'description', 'maintainer', 'url', 'license']
    BUILD_KEYS     = ['cmds', 'version_cmd', 'dependencies']
    CRAWLER_KEYS   = ['url', 'github_release', 'filters']
    FILTER_KEYS    = ['include', 'exclude']
    TESTS_KEYS     = ['targets', 'cmds']
    # Sections describing how to build a package (not available for upstream packages retrieved by the crawler)
    BUILD_SECTIONS = ['release', 'build', 'users', 'directories', 'files', 'systemd_units', 'scripts', 'deb', 'rpm']
    USER_KEYS      = ['name', 'group', 'home', 'shell', 'comment']
    DIRECTORY_KEYS = ['path', 'mode', 'owner', 'group']
    FILE_KEYS      = ['build_src', 'files_src', 'dest', 'mode', 'owner', 'group', 'config']
    UNIT_KEYS      = ['name', 'enable']
    SCRIPT_KEYS    = ['preinst', 'postinst', 'prerm', 'postrm']
    DEB_KEYS       = ['dependencies', 'recommends', 'suggests', 'conflicts', 'provides', 'replaces', 'section',
                      'priority']
    RPM_KEYS       = ['dependencies', 'recommends', 'suggests', 'conflicts', 'provides', 'obsoletes',
                      'autoreqprov']

    # Patterns
    NAME_PATTERN     = r'[a-z0-9][a-z0-9.+-]+'
    ACCOUNT_PATTERN  = r'[a-z_][a-z0-9_.-]{0,31}'
    MODE_PATTERN     = r'[0-7]{3,4}'
    UNIT_PATTERN     = r'[A-Za-z0-9:_.@-]+\.[a-z]+'
    SELECTOR_PATTERN = r'[a-z][a-z0-9.]*'
    GITHUB_PATTERN   = r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+'

    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Read and validate a package definition file
    #
    #-------------------------------------------------------------------------------------------------------------------
    def __init__(self, definitionFile: str):
        self.file    = definitionFile
        self.name    = os.path.basename(definitionFile)[:-len('.yml')]
        self.utils   = Utils()
        self.context = ''

        # Read YAML
        try:
            with open(definitionFile, encoding = 'utf-8') as stream:
                self.definition = yaml.safe_load(stream)
        except Exception as e:
            raise Exception('could not read definition file: ' + str(e))

        if not isinstance(self.definition, dict):
            raise Exception('invalid definition: the file must contain a YAML mapping')

        # Validate the base definition
        self.validate(self.base(), '')

        # Validate each override, merged over the base definition
        overrides = self.definition.get('overrides', {})
        self.context = ''
        self.checkType(overrides, dict, 'overrides', 'a mapping')

        for selector, override in overrides.items():
            self.context = ''
            self.checkSelector(selector, 'overrides')
            self.checkType(override, dict, 'overrides.' + str(selector), 'a mapping')

            for key in ['name', 'targets', 'overrides', 'repositories']:
                if key in override:
                    self.fail('overrides.' + selector + '.' + key, 'cannot be overridden')

            # The systems where the package is tested are the same for every target
            if isinstance(override.get('tests'), dict) and 'targets' in override['tests']:
                self.fail('overrides.' + selector + '.tests.targets', 'cannot be overridden')

            self.validate(self.utils.deepMerge(self.base(), override), 'overrides.' + selector + ' > ')

        # Validate the repositories (Repomanager local repository snapshot or 'todo' for each selector)
        repositories = self.definition.get('repositories', {})
        self.context = ''
        self.checkType(repositories, dict, 'repositories', 'a mapping')

        for selector, repository in repositories.items():
            self.checkSelector(selector, 'repositories')

            if repository == 'todo':
                continue

            key = 'repositories.' + str(selector)
            self.checkType(repository, dict, key, 'a mapping (id, snapshot) or "todo"')

            for name in repository:
                if name not in ['id', 'snapshot']:
                    self.fail(key + '.' + str(name), 'unknown key (allowed: id, snapshot)')

            for name in ['id', 'snapshot']:
                value = repository.get(name)

                if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                    self.fail(key + '.' + name, 'must be a positive integer')


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the definition without its overrides and repositories sections
    #
    #-------------------------------------------------------------------------------------------------------------------
    def base(self):
        definition = copy.deepcopy(self.definition)
        definition.pop('overrides', None)
        definition.pop('repositories', None)

        return definition


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Return the definition to use on a system (overrides applied from the least to the most
    #   specific selector) and its repository ({id, snapshot} of a local repository, None if not configured)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def resolve(self, selectors: list):
        definition   = self.base()
        overrides    = self.definition.get('overrides', {})
        repositories = self.definition.get('repositories', {})
        repository   = None

        for selector in selectors:
            if selector in overrides:
                definition = self.utils.deepMerge(definition, overrides[selector])

            if selector in repositories:
                repository = repositories[selector]

        # 'todo': repository not created yet
        if not isinstance(repository, dict):
            repository = None
        else:
            repository = {'id': repository['id'], 'snapshot': repository['snapshot']}

        return definition, repository


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Validate a definition (base definition or base definition merged with an override)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def validate(self, definition: dict, context: str):
        self.context = context

        self.checkKeys(definition, self.TOP_KEYS, '')

        for key in self.REQUIRED_KEYS:
            if key not in definition:
                self.fail(key, 'is required')

        # General properties
        self.checkString(definition['name'], 'name', self.NAME_PATTERN)

        if definition['name'] != self.name:
            self.fail('name', 'must match the definition file name (' + self.name + ')')

        for key in ['description', 'maintainer', 'url', 'license']:
            self.checkString(definition[key], key)

        if 'long_description' in definition:
            self.checkString(definition['long_description'], 'long_description', multiLine = True)

        if 'release' in definition:
            release = definition['release']

            if not isinstance(release, int) or isinstance(release, bool) or release < 1:
                self.fail('release', 'must be a positive integer')

        if 'architectures' in definition:
            architectures = definition['architectures']

            if isinstance(architectures, list):
                if not architectures:
                    self.fail('architectures', 'must not be empty')

                for index, arch in enumerate(architectures):
                    if not isinstance(arch, str) or System.canonicalArchitecture(arch) is None:
                        self.fail('architectures[' + str(index) + ']', 'unknown architecture (valid values: ' + ', '.join(sorted(System.ARCHITECTURES)) + ')')
            elif architectures not in ['any', 'all']:
                self.fail('architectures', 'must be "any", "all" or a list of architectures')

        if 'targets' in definition:
            targets = definition['targets']
            self.checkType(targets, list, 'targets', 'a list of selectors')

            if not targets:
                self.fail('targets', 'must not be empty')

            for index, selector in enumerate(targets):
                self.checkSelector(selector, 'targets[' + str(index) + ']')

        if ('build' in definition) == ('crawler' in definition):
            self.fail('', 'must have either a "build" or a "crawler" section')

        # Installation tests (built and upstream packages)
        if 'tests' in definition:
            tests = definition['tests']
            self.checkKeys(tests, self.TESTS_KEYS, 'tests')

            if 'targets' in tests:
                self.checkType(tests['targets'], list, 'tests.targets', 'a list of selectors')

                if not tests['targets']:
                    self.fail('tests.targets', 'must not be empty')

                for index, selector in enumerate(tests['targets']):
                    self.checkSelector(selector, 'tests.targets[' + str(index) + ']')

            if 'cmds' in tests:
                self.checkString(tests['cmds'], 'tests.cmds', multiLine = True)

        # Upstream packages retrieved by the crawler (uploaded as is)
        if 'crawler' in definition:
            self.validateCrawler(definition)
            return

        # Build
        build = definition['build']
        self.checkKeys(build, self.BUILD_KEYS, 'build')

        if 'cmds' not in build:
            self.fail('build.cmds', 'is required')

        self.checkString(build['cmds'], 'build.cmds', multiLine = True)

        if 'version_cmd' in build:
            self.checkString(build['version_cmd'], 'build.version_cmd', multiLine = True)

        if 'dependencies' in build:
            self.checkKeys(build['dependencies'], ['deb', 'rpm'], 'build.dependencies')

            for packageFormat, packages in build['dependencies'].items():
                self.checkStringList(packages, 'build.dependencies.' + packageFormat)

        # Users
        for index, user in enumerate(self.getList(definition, 'users')):
            path = 'users[' + str(index) + ']'
            self.checkKeys(user, self.USER_KEYS, path)

            if 'name' not in user:
                self.fail(path + '.name', 'is required')

            self.checkString(user['name'], path + '.name', self.ACCOUNT_PATTERN)

            if 'group' in user:
                self.checkString(user['group'], path + '.group', self.ACCOUNT_PATTERN)
            if 'home' in user:
                self.checkAbsolutePath(user['home'], path + '.home')
            if 'shell' in user:
                self.checkAbsolutePath(user['shell'], path + '.shell')
            if 'comment' in user:
                self.checkString(user['comment'], path + '.comment')

        # Directories
        for index, directory in enumerate(self.getList(definition, 'directories')):
            path = 'directories[' + str(index) + ']'
            self.checkKeys(directory, self.DIRECTORY_KEYS, path)

            if 'path' not in directory:
                self.fail(path + '.path', 'is required')

            self.checkAbsolutePath(directory['path'], path + '.path')

            if self.normalizePath(directory['path']) in self.SYSTEM_DIRECTORIES:
                self.fail(path + '.path', 'is a system directory: it must not be declared (missing parent directories are created automatically)')

            self.checkAttributes(directory, path)

        # Files
        for index, file in enumerate(self.getList(definition, 'files')):
            path = 'files[' + str(index) + ']'
            self.checkKeys(file, self.FILE_KEYS, path)

            if ('build_src' in file) == ('files_src' in file):
                self.fail(path, 'must have either a "build_src" or a "files_src" key')

            for key in ['build_src', 'files_src']:
                if key in file:
                    self.checkRelativePath(file[key], path + '.' + key)

            if 'dest' not in file:
                self.fail(path + '.dest', 'is required')

            self.checkAbsolutePath(file['dest'], path + '.dest')

            if self.normalizePath(file['dest']) in self.SYSTEM_DIRECTORIES:
                self.fail(path + '.dest', 'is a system directory: use the full destination path of the file or directory')

            self.checkAttributes(file, path)

            if 'config' in file:
                self.checkType(file['config'], bool, path + '.config', 'a boolean')

        # Systemd units
        for index, unit in enumerate(self.getList(definition, 'systemd_units')):
            path = 'systemd_units[' + str(index) + ']'

            if isinstance(unit, dict):
                self.checkKeys(unit, self.UNIT_KEYS, path)

                if 'name' not in unit:
                    self.fail(path + '.name', 'is required')

                self.checkString(unit['name'], path + '.name', self.UNIT_PATTERN)

                if 'enable' in unit:
                    self.checkType(unit['enable'], bool, path + '.enable', 'a boolean')
            else:
                self.checkString(unit, path, self.UNIT_PATTERN)

        # Maintainer scripts
        if 'scripts' in definition:
            self.checkKeys(definition['scripts'], self.SCRIPT_KEYS, 'scripts')

            for key, script in definition['scripts'].items():
                self.checkString(script, 'scripts.' + key, multiLine = True)

        # Format specific properties
        for packageFormat, keys in [('deb', self.DEB_KEYS), ('rpm', self.RPM_KEYS)]:
            if packageFormat not in definition:
                continue

            section = definition[packageFormat]
            self.checkKeys(section, keys, packageFormat)

            for key, value in section.items():
                path = packageFormat + '.' + key

                if key in ['section', 'priority']:
                    self.checkString(value, path)
                elif key == 'autoreqprov':
                    self.checkType(value, bool, path, 'a boolean')
                else:
                    self.checkStringList(value, path)


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Validate the crawler section (upstream packages retrieved from a web page, a direct URL or a
    #   GitHub release)
    #
    #-------------------------------------------------------------------------------------------------------------------
    def validateCrawler(self, definition: dict):
        for key in self.BUILD_SECTIONS:
            if key in definition:
                self.fail(key, 'is not available with "crawler" (the upstream packages are uploaded as is)')

        crawler = definition['crawler']
        self.checkKeys(crawler, self.CRAWLER_KEYS, 'crawler')

        if ('url' in crawler) == ('github_release' in crawler):
            self.fail('crawler', 'must have either a "url" or a "github_release" key')

        if 'url' in crawler:
            self.checkString(crawler['url'], 'crawler.url', r'https?://[^\s/]+(/\S*)?')

        if 'github_release' in crawler:
            self.checkString(crawler['github_release'], 'crawler.github_release', self.GITHUB_PATTERN)

            if any(part in ['.', '..'] for part in crawler['github_release'].split('/')):
                self.fail('crawler.github_release', 'must be an "owner/repository" name')

        if 'filters' in crawler:
            self.checkKeys(crawler['filters'], self.FILTER_KEYS, 'crawler.filters')

            for key, patterns in crawler['filters'].items():
                path = 'crawler.filters.' + key

                if isinstance(patterns, str):
                    patterns = [patterns]

                self.checkStringList(patterns, path)

                for pattern in patterns:
                    try:
                        re.compile(pattern)
                    except re.error as e:
                        self.fail(path, 'has an invalid regular expression "' + pattern + '": ' + str(e))


    #-------------------------------------------------------------------------------------------------------------------
    #
    #   Validation helpers
    #
    #-------------------------------------------------------------------------------------------------------------------
    def fail(self, path: str, message: str):
        raise Exception('invalid definition: ' + self.context + (path + ' ' if path != '' else '') + message)

    def checkType(self, value, expectedType, path: str, description: str):
        if not isinstance(value, expectedType):
            self.fail(path, 'must be ' + description)

    def checkKeys(self, value, allowedKeys: list, path: str):
        self.checkType(value, dict, path if path != '' else 'definition', 'a mapping')

        for key in value:
            if key not in allowedKeys:
                self.fail((path + '.' if path != '' else '') + str(key), 'is not a valid key (valid keys: ' + ', '.join(allowedKeys) + ')')

    def getList(self, definition: dict, key: str):
        value = definition.get(key, [])
        self.checkType(value, list, key, 'a list')

        return value

    def checkString(self, value, path: str, pattern: str = None, multiLine: bool = False):
        if not isinstance(value, str) or value.strip() == '':
            self.fail(path, 'must be a non-empty string')

        if not multiLine and '\n' in value.strip():
            self.fail(path, 'must be a single line')

        if pattern is not None and re.fullmatch(pattern, value) is None:
            self.fail(path, 'has an invalid value "' + value + '" (expected pattern: ' + pattern + ')')

    def checkStringList(self, value, path: str):
        self.checkType(value, list, path, 'a list')

        for index, item in enumerate(value):
            self.checkString(item, path + '[' + str(index) + ']')

    def checkSelector(self, selector, path: str):
        if not isinstance(selector, str) or re.fullmatch(self.SELECTOR_PATTERN, selector) is None:
            self.fail(path + '.' + str(selector), 'is not a valid selector (examples: deb, rpm, debian, debian12, bookworm, ubuntu24.04, el9, fedora42)')

    def normalizePath(self, path: str):
        return posixpath.normpath(path)

    def checkAbsolutePath(self, value, path: str):
        self.checkString(value, path)

        if not value.startswith('/') or value.startswith('//') or self.normalizePath(value) != value.rstrip('/') or value == '/':
            self.fail(path, 'must be a normalized absolute path (got "' + value + '")')

        if self.normalizePath(value).split('/')[1] == 'DEBIAN':
            self.fail(path, 'must not be in the reserved /DEBIAN directory')

    def checkRelativePath(self, value, path: str):
        self.checkString(value, path)

        if value.startswith('/') or '..' in value.split('/'):
            self.fail(path, 'must be a relative path without ".." (got "' + value + '")')

    def checkAttributes(self, entry: dict, path: str):
        if 'mode' in entry:
            mode = entry['mode']

            if not isinstance(mode, str) or re.fullmatch(self.MODE_PATTERN, mode) is None:
                self.fail(path + '.mode', 'must be a quoted octal string, e.g. mode: "755" (got ' + repr(mode) + ')')

        for key in ['owner', 'group']:
            if key in entry:
                self.checkString(entry[key], path + '.' + key, self.ACCOUNT_PATTERN)
