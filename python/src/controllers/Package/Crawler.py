# coding: utf-8

# Import libraries
import os
import re
import json
import time
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

# Number of attempts of each HTTP request (transient errors only)
ATTEMPTS = 3

class LinkParser(HTMLParser):
    #-----------------------------------------------------------------------------------------------
    #
    #   Collect the href attributes of an HTML page
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        for attribute, value in attrs:
            if attribute == 'href' and value:
                self.links.append(value)


class Crawler:
    #-----------------------------------------------------------------------------------------------
    #
    #   Retrieve upstream deb or rpm packages (uploaded as is, nothing is built): every package link
    #   of an HTML page, a direct package URL, or the assets of the latest release of a GitHub
    #   repository, selected by the optional include/exclude regular expressions (matched against
    #   the package URL)
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, definition: dict, packageFormat: str):
        self.url           = definition.get('url')
        self.githubRelease = definition.get('github_release')
        self.extension     = '.' + packageFormat
        filters            = definition.get('filters', {})
        self.include       = [re.compile(pattern) for pattern in Crawler.patterns(filters.get('include', []))]
        self.exclude       = [re.compile(pattern) for pattern in Crawler.patterns(filters.get('exclude', []))]


    #-----------------------------------------------------------------------------------------------
    #
    #   Return a filter as a list of patterns (a single pattern can be given as a string)
    #
    #-----------------------------------------------------------------------------------------------
    @staticmethod
    def patterns(value):
        return [value] if isinstance(value, str) else value


    #-----------------------------------------------------------------------------------------------
    #
    #   Download the matching packages in a directory, return their paths
    #
    #-----------------------------------------------------------------------------------------------
    def download(self, directory: str):
        urls = self.packageUrls()

        if not urls:
            raise Exception('crawler: no ' + self.extension + ' package matches the source and filters')

        os.makedirs(directory, exist_ok = True)
        paths = []

        for url in urls:
            filename = self.filename(url)
            path     = os.path.join(directory, filename)

            if path in paths:
                raise Exception('crawler: several package URLs have the same file name: ' + filename)

            try:
                with self.open(url, 120) as response, open(path + '.part', 'wb') as file:
                    shutil.copyfileobj(response, file)

                os.rename(path + '.part', path)
            except Exception as e:
                raise Exception('crawler: could not download ' + url + ': ' + str(e))

            paths.append(path)

        return paths


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the URLs of the matching packages
    #
    #-----------------------------------------------------------------------------------------------
    def packageUrls(self):
        # Assets of the latest GitHub release (drafts and pre-releases are never the latest release)
        if self.githubRelease is not None:
            apiUrl = 'https://api.github.com/repos/' + self.githubRelease + '/releases/latest'

            try:
                with self.open(apiUrl, 30, github = True) as response:
                    release = json.loads(response.read().decode('utf-8'))
            except Exception as e:
                raise Exception('crawler: could not retrieve the latest release of ' + self.githubRelease + ': ' + str(e))

            return self.select([asset.get('browser_download_url', '') for asset in release.get('assets', [])], None)

        # Direct package URL
        if self.isPackage(self.url):
            return self.select([self.url], None)

        # HTML page listing packages
        try:
            with self.open(self.url, 30) as response:
                page    = response.read().decode('utf-8', 'replace')
                baseUrl = response.geturl()
        except Exception as e:
            raise Exception('crawler: could not retrieve ' + self.url + ': ' + str(e))

        parser = LinkParser()
        parser.feed(page)

        return self.select(parser.links, baseUrl)


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the package URLs (resolved, sorted, without duplicates) matching the filters
    #   (source packages are never selected)
    #
    #-----------------------------------------------------------------------------------------------
    def select(self, links: list, baseUrl: str):
        urls = set()

        for link in links:
            url = urllib.parse.urljoin(baseUrl, link) if baseUrl is not None else link

            if urllib.parse.urlparse(url).scheme not in ['http', 'https'] or not self.isPackage(url):
                continue

            if self.filename(url).endswith(('.src.rpm', '.nosrc.rpm')):
                continue

            if self.include and not any(pattern.search(url) for pattern in self.include):
                continue

            if any(pattern.search(url) for pattern in self.exclude):
                continue

            urls.add(url)

        return sorted(urls)


    #-----------------------------------------------------------------------------------------------
    #
    #   URL helpers
    #
    #-----------------------------------------------------------------------------------------------
    def filename(self, url: str):
        return urllib.parse.unquote(os.path.basename(urllib.parse.urlparse(url).path))

    def isPackage(self, url: str):
        filename = self.filename(url)

        return filename.endswith(self.extension) and filename not in ['', '.', '..'] and '/' not in filename and '\\' not in filename


    #-----------------------------------------------------------------------------------------------
    #
    #   Open a URL (retried on transient errors), return the response
    #
    #-----------------------------------------------------------------------------------------------
    def open(self, url: str, timeout: int, github: bool = False):
        headers = {'User-Agent': 'package-factory'}

        # Authenticated GitHub API requests have a much higher rate limit (GITHUB_TOKEN is provided by the CI)
        if github:
            headers['Accept'] = 'application/vnd.github+json'

            if os.environ.get('GITHUB_TOKEN', '') != '':
                headers['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']

        for attempt in range(1, ATTEMPTS + 1):
            try:
                return urllib.request.urlopen(urllib.request.Request(url, headers = headers), timeout = timeout)
            except urllib.error.HTTPError as e:
                if (e.code < 500 and e.code != 429) or attempt == ATTEMPTS:
                    raise Exception('HTTP error ' + str(e.code) + ' ' + str(e.reason))
            except (urllib.error.URLError, OSError) as e:
                if attempt == ATTEMPTS:
                    raise Exception(str(getattr(e, 'reason', e)))

            time.sleep(5 * attempt)


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the name, version, release and architecture of a package file (from its metadata)
    #
    #-----------------------------------------------------------------------------------------------
    @staticmethod
    def packageFields(path: str, packageFormat: str):
        if packageFormat == 'deb':
            command = ['dpkg-deb', '--show', '--showformat', '${Package}\\t${Version}\\t${Architecture}', path]
        else:
            command = ['rpm', '-qp', '--queryformat', '%{NAME}\\t%{VERSION}\\t%{RELEASE}\\t%{ARCH}', path]

        try:
            result = subprocess.run(command, stdout = subprocess.PIPE, stderr = subprocess.PIPE)
        except OSError as e:
            raise Exception('could not run ' + command[0] + ': ' + str(e))

        if result.returncode != 0:
            raise Exception('could not read the metadata of ' + os.path.basename(path) + ': ' + result.stderr.decode('utf-8', 'replace').strip())

        fields = result.stdout.decode('utf-8', 'replace').strip().split('\t')

        if packageFormat == 'rpm':
            if len(fields) != 4:
                raise Exception('unexpected metadata of ' + os.path.basename(path) + ': ' + '\t'.join(fields))

            return {'name': fields[0], 'version': fields[1], 'release': fields[2], 'arch': fields[3], 'upstream_version': fields[1] + '-' + fields[2]}

        if len(fields) != 3:
            raise Exception('unexpected metadata of ' + os.path.basename(path) + ': ' + '\t'.join(fields))

        return Crawler.debFields(fields[0], fields[1], fields[2])


    #-----------------------------------------------------------------------------------------------
    #
    #   Split a deb version ([epoch:]upstream[-revision]) into its upstream version and revision
    #
    #-----------------------------------------------------------------------------------------------
    @staticmethod
    def debFields(name: str, fullVersion: str, arch: str):
        version  = fullVersion.split(':', 1)[-1]
        revision = ''

        if '-' in version:
            version, revision = version.rsplit('-', 1)

        return {'name': name, 'version': version, 'release': revision, 'arch': arch, 'upstream_version': fullVersion}
