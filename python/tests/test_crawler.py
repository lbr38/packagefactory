# coding: utf-8

# Unit tests of the crawler (standard library only)
# Usage: python3 -m unittest discover -s python/tests

# Import libraries
import io
import os
import sys
import json
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import classes
from src.controllers.Package.Crawler import Crawler

class FakeResponse(io.BytesIO):
    #-----------------------------------------------------------------------------------------------
    #
    #   HTTP response returned by the mocked Crawler.open
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, content: bytes, url: str = ''):
        super().__init__(content)
        self.url = url

    def geturl(self):
        return self.url


class CrawlerTests(unittest.TestCase):
    #-----------------------------------------------------------------------------------------------
    #
    #   Link selection
    #
    #-----------------------------------------------------------------------------------------------
    def test_select_resolves_and_filters_links(self):
        crawler = Crawler({'url': 'https://example.org/pool/', 'filters': {'include': ['amd64|all'], 'exclude': 'debug'}}, 'deb')
        links   = [
            'tool_1.0_amd64.deb',
            '/other/tool_1.0_all.deb',
            'tool-debug_1.0_amd64.deb',
            'tool_1.0_arm64.deb',
            'tool_1.0_amd64.deb',
            'tool_1.0.x86_64.rpm',
            'mailto:tool_1.0_amd64.deb',
            'index.html',
        ]

        self.assertEqual(crawler.select(links, 'https://example.org/pool/'), [
            'https://example.org/other/tool_1.0_all.deb',
            'https://example.org/pool/tool_1.0_amd64.deb',
        ])

    def test_select_ignores_source_packages(self):
        crawler = Crawler({'github_release': 'owner/tool'}, 'rpm')
        links   = ['https://example.org/tool-1.0-1.noarch.rpm', 'https://example.org/tool-1.0-1.src.rpm']

        self.assertEqual(crawler.select(links, None), ['https://example.org/tool-1.0-1.noarch.rpm'])

    def test_filename_is_decoded(self):
        crawler = Crawler({'url': 'https://example.org/'}, 'deb')

        self.assertEqual(crawler.filename('https://example.org/a/tool%2B1_1.0_all.deb?x=1'), 'tool+1_1.0_all.deb')
        self.assertFalse(crawler.isPackage('https://example.org/a/tool%2F1.deb'))


    #-----------------------------------------------------------------------------------------------
    #
    #   Sources
    #
    #-----------------------------------------------------------------------------------------------
    def test_html_page_links(self):
        crawler = Crawler({'url': 'https://example.org/pool/'}, 'deb')
        page    = b'<a href="tool_1.0_all.deb">tool</a> <a href="../index.html">up</a>'

        with mock.patch.object(Crawler, 'open', return_value = FakeResponse(page, 'https://example.org/pool/')):
            self.assertEqual(crawler.packageUrls(), ['https://example.org/pool/tool_1.0_all.deb'])

    def test_direct_package_url(self):
        crawler = Crawler({'url': 'https://example.org/tool_1.0_all.deb'}, 'deb')

        with mock.patch.object(Crawler, 'open') as request:
            self.assertEqual(crawler.packageUrls(), ['https://example.org/tool_1.0_all.deb'])
            request.assert_not_called()

    def test_github_release_assets(self):
        crawler = Crawler({'github_release': 'owner/tool'}, 'deb')
        release = {'assets': [
            {'browser_download_url': 'https://github.com/owner/tool/releases/download/v1.0/tool_1.0_all.deb'},
            {'browser_download_url': 'https://github.com/owner/tool/releases/download/v1.0/tool-1.0-1.noarch.rpm'},
        ]}

        with mock.patch.object(Crawler, 'open', return_value = FakeResponse(json.dumps(release).encode('utf-8'))) as request:
            self.assertEqual(crawler.packageUrls(), ['https://github.com/owner/tool/releases/download/v1.0/tool_1.0_all.deb'])
            self.assertEqual(request.call_args[0][0], 'https://api.github.com/repos/owner/tool/releases/latest')

    def test_download_fails_without_matching_package(self):
        crawler = Crawler({'url': 'https://example.org/pool/'}, 'rpm')

        with mock.patch.object(Crawler, 'open', return_value = FakeResponse(b'<a href="tool_1.0_all.deb">', 'https://example.org/pool/')):
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaisesRegex(Exception, 'no .rpm package matches'):
                    crawler.download(directory)

    def test_download_writes_packages(self):
        crawler = Crawler({'url': 'https://example.org/tool_1.0_all.deb'}, 'deb')

        with mock.patch.object(Crawler, 'open', return_value = FakeResponse(b'content')):
            with tempfile.TemporaryDirectory() as directory:
                paths = crawler.download(directory)

                self.assertEqual(paths, [os.path.join(directory, 'tool_1.0_all.deb')])
                self.assertEqual(sorted(os.listdir(directory)), ['tool_1.0_all.deb'])

                with open(paths[0], 'rb') as file:
                    self.assertEqual(file.read(), b'content')


    #-----------------------------------------------------------------------------------------------
    #
    #   Package metadata
    #
    #-----------------------------------------------------------------------------------------------
    def test_deb_version_fields(self):
        self.assertEqual(Crawler.debFields('tool', '1:2.3-4ubuntu1', 'all'), {
            'name': 'tool', 'version': '2.3', 'release': '4ubuntu1', 'arch': 'all', 'upstream_version': '1:2.3-4ubuntu1'
        })
        self.assertEqual(Crawler.debFields('tool', '2.3', 'amd64')['release'], '')


if __name__ == '__main__':
    unittest.main()
