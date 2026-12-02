# coding: utf-8

# Import libraries
import os
import json
import uuid
import mimetypes
import urllib.error
import urllib.request

class HttpRequest:
    #-----------------------------------------------------------------------------------------------
    #
    #   HTTP client for the Repomanager API v3 (standard library only)
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, apiKey: str, timeout: int = 300):
        self.apiKey  = apiKey
        self.timeout = timeout


    #-----------------------------------------------------------------------------------------------
    #
    #   POST request uploading files (multipart/form-data), return the JSON response
    #
    #-----------------------------------------------------------------------------------------------
    def postFiles(self, url: str, field: str, filePaths: list, fields: dict = None):
        boundary = uuid.uuid4().hex
        body     = b''

        for name, value in (fields or {}).items():
            body += ('--' + boundary + '\r\n'
                     + 'Content-Disposition: form-data; name="' + name + '"\r\n\r\n'
                     + value + '\r\n').encode('utf-8')

        for filePath in filePaths:
            filename = os.path.basename(filePath)
            mimeType = mimetypes.guess_type(filename)[0] or 'application/octet-stream'

            with open(filePath, 'rb') as file:
                content = file.read()

            body += ('--' + boundary + '\r\n'
                     + 'Content-Disposition: form-data; name="' + field + '"; filename="' + filename + '"\r\n'
                     + 'Content-Type: ' + mimeType + '\r\n\r\n').encode('utf-8')
            body += content
            body += b'\r\n'

        body += ('--' + boundary + '--\r\n').encode('utf-8')

        return self.send('POST', url, body, 'multipart/form-data; boundary=' + boundary)


    #-----------------------------------------------------------------------------------------------
    #
    #   GET and POST (JSON body) requests, return the JSON response
    #
    #-----------------------------------------------------------------------------------------------
    def get(self, url: str):
        return self.send('GET', url)

    def post(self, url: str, data: dict):
        return self.send('POST', url, json.dumps(data).encode('utf-8'), 'application/json')


    #-----------------------------------------------------------------------------------------------
    #
    #   Send a request, return the JSON response ({'data': ..., 'meta': {'message': ...}})
    #
    #-----------------------------------------------------------------------------------------------
    def send(self, method: str, url: str, body: bytes = None, contentType: str = None):
        headers = {
            'Accept':        'application/json',
            'Authorization': 'Bearer ' + self.apiKey,
            'User-Agent':    'packaging-tool',
        }

        if contentType is not None:
            headers['Content-Type'] = contentType

        request = urllib.request.Request(url, data = body, method = method, headers = headers)

        try:
            with urllib.request.urlopen(request, timeout = self.timeout) as response:
                text = response.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            raise Exception('HTTP request error: ' + self.problem(e.read().decode('utf-8', 'replace'), e))
        except urllib.error.URLError as e:
            raise Exception('HTTP request error: ' + str(e.reason))
        except OSError as e:
            raise Exception('HTTP request error: ' + str(e))

        try:
            data = json.loads(text)
        except ValueError:
            raise Exception('HTTP request error: invalid JSON response from ' + url)

        if not isinstance(data, dict):
            raise Exception('HTTP request error: unexpected response from ' + url)

        return data


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the message of an error response (Problem Details, RFC 9457), or the HTTP status
    #
    #-----------------------------------------------------------------------------------------------
    def problem(self, text: str, error: urllib.error.HTTPError):
        status = 'HTTP ' + str(error.code) + ' ' + str(error.reason)

        try:
            data = json.loads(text)
        except ValueError:
            return status

        if not isinstance(data, dict) or not data.get('detail'):
            return status

        message = str(data['detail']) + ' (' + str(data.get('code', status)) + ')'

        # Parameters in error: body field (pointer) or query parameter
        for item in data.get('errors') or []:
            if isinstance(item, dict):
                message += '\n' + str(item.get('pointer') or item.get('parameter') or '') + ': ' + str(item.get('detail', ''))

        return message


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the message of a response ('meta.message', empty if not set)
    #
    #-----------------------------------------------------------------------------------------------
    @staticmethod
    def message(response: dict):
        meta = response.get('meta')

        if not isinstance(meta, dict) or not meta.get('message'):
            return ''

        return str(meta['message'])
