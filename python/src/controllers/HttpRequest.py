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
    #   HTTP client for the Repomanager API (standard library only)
    #
    #-----------------------------------------------------------------------------------------------
    def __init__(self, apiKey: str, timeout: int = 300):
        self.apiKey  = apiKey
        self.timeout = timeout


    #-----------------------------------------------------------------------------------------------
    #
    #   POST request uploading a file (multipart/form-data), return the response messages
    #
    #-----------------------------------------------------------------------------------------------
    def postFile(self, url: str, filePath: str, fields: dict = None):
        boundary = uuid.uuid4().hex
        filename = os.path.basename(filePath)
        mimeType = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
        body     = b''

        for name, value in (fields or {}).items():
            body += ('--' + boundary + '\r\n'
                     + 'Content-Disposition: form-data; name="' + name + '"\r\n\r\n'
                     + value + '\r\n').encode('utf-8')

        with open(filePath, 'rb') as file:
            content = file.read()

        body += ('--' + boundary + '\r\n'
                 + 'Content-Disposition: form-data; name="file1"; filename="' + filename + '"\r\n'
                 + 'Content-Type: ' + mimeType + '\r\n\r\n').encode('utf-8')
        body += content
        body += ('\r\n--' + boundary + '--\r\n').encode('utf-8')

        return self.send('POST', url, body, 'multipart/form-data; boundary=' + boundary)


    #-----------------------------------------------------------------------------------------------
    #
    #   PUT request with a JSON body, return the response messages
    #
    #-----------------------------------------------------------------------------------------------
    def put(self, url: str, data: dict):
        return self.send('PUT', url, json.dumps(data).encode('utf-8'), 'application/json')


    #-----------------------------------------------------------------------------------------------
    #
    #   Send a request, return the messages of the response ('message' key of the JSON response)
    #
    #-----------------------------------------------------------------------------------------------
    def send(self, method: str, url: str, body: bytes, contentType: str):
        request = urllib.request.Request(url, data = body, method = method, headers = {
            'Authorization': 'Bearer ' + self.apiKey,
            'Content-Type':  contentType,
            'User-Agent':    'packaging-tool',
        })

        try:
            with urllib.request.urlopen(request, timeout = self.timeout) as response:
                text = response.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            # Error messages of the API ('message_error' key), or HTTP status
            messages = self.messages(e.read().decode('utf-8', 'replace'), 'message_error')

            if not messages:
                messages = ['HTTP ' + str(e.code) + ' ' + str(e.reason)]

            raise Exception('HTTP request error: ' + '\n'.join(messages))
        except urllib.error.URLError as e:
            raise Exception('HTTP request error: ' + str(e.reason))
        except OSError as e:
            raise Exception('HTTP request error: ' + str(e))

        return self.messages(text, 'message')


    #-----------------------------------------------------------------------------------------------
    #
    #   Return the messages of a JSON response key (string or list of strings)
    #
    #-----------------------------------------------------------------------------------------------
    def messages(self, text: str, key: str):
        try:
            data = json.loads(text)
        except ValueError:
            return []

        if not isinstance(data, dict) or key not in data:
            return []

        if isinstance(data[key], list):
            return [str(message) for message in data[key]]

        return [str(data[key])]
