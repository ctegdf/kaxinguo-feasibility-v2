"""Serve the local Chinese planner console and its session API."""

from argparse import ArgumentParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from interactive_session import SessionStore

WEB = Path(__file__).resolve().parent / 'web'
ASSETS = {
    '/': ('index.html', 'text/html'),
    '/index.html': ('index.html', 'text/html'),
    '/style.css': ('style.css', 'text/css'),
    '/app.js': ('app.js', 'text/javascript'),
    '/semantic-map.css': ('semantic-map.css', 'text/css'),
    '/semantic-map.js': ('semantic-map.js', 'text/javascript'),
}
SESSION = re.compile(r'/api/sessions/([0-9a-f]{32})(?:/(input|replay))?')


class ConsoleHandler(BaseHTTPRequestHandler):
    def _send(self, status, payload, content_type):
        self.send_response(status)
        self.send_header('Content-Type', content_type + '; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def _json(self, status, data):
        self._send(status, json.dumps(data, ensure_ascii=False, allow_nan=False).encode(), 'application/json')

    def _input(self):
        if self.headers.get_content_type() != 'application/json':
            raise ValueError('提交内容须使用 JSON。')
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 1_048_576:
            raise ValueError('提交内容为空或超过 1 MiB。')
        try:
            data = json.loads(self.rfile.read(size), parse_constant=_invalid_constant)
        except (ValueError, RecursionError):
            raise ValueError('提交内容须为有效 JSON。') from None
        if not isinstance(data, dict):
            raise ValueError('提交内容须为 JSON 对象。')
        return data

    def do_GET(self):
        path = urlsplit(self.path).path
        store = self.server.store
        if path in ASSETS:
            name, typ = ASSETS[path]
            try:
                source = (WEB / name).read_bytes()
            except FileNotFoundError:
                self._json(HTTPStatus.NOT_FOUND, {'error': '网页资源不存在。'})
                return
            self._send(HTTPStatus.OK, source, typ)
            return
        if path == '/api/config':
            semantic_map = store.shared['Semantic_Map']
            config = store.config()
            config['semantic_map'] = {
                'id': semantic_map['map_id'], 'version': semantic_map['map_version'],
                'locations': [{'id': item['location_id'], 'label': item['name'], 'type': item['type'],
                               'connected_to': item['connected_to']} for item in semantic_map['locations']],
            }
            self._json(HTTPStatus.OK, config)
            return
        match = SESSION.fullmatch(path)
        if match and match[2] != 'input':
            try:
                data = store.replay(match[1]) if match[2] == 'replay' else store.get(match[1])
            except FileNotFoundError:
                self._json(HTTPStatus.NOT_FOUND, {'error': '会话不存在。'})
            else:
                self._json(HTTPStatus.OK, data)
            return
        self._json(HTTPStatus.NOT_FOUND, {'error': '地址不存在。'})

    def do_POST(self):
        path = urlsplit(self.path).path
        match = SESSION.fullmatch(path)
        if path != '/api/sessions' and not (match and match[2] == 'input'):
            self._json(HTTPStatus.NOT_FOUND, {'error': '地址不存在。'})
            return
        store = self.server.store
        try:
            payload = self._input()
            if path == '/api/sessions':
                if set(payload) - {'instruction', 'location', 'mode', 'scenario', 'model'}:
                    raise ValueError('含未知的会话字段。')
                data = store.create(**payload)
                status = HTTPStatus.CREATED
            else:
                if set(payload) - {'action', 'text', 'fields', 'call_id', 'revision', 'submission_id'}:
                    raise ValueError('含未知的提交字段。')
                data = store.submit(match[1], **payload)
                status = HTTPStatus.OK
        except FileNotFoundError:
            self._json(HTTPStatus.NOT_FOUND, {'error': '会话不存在。'})
        except (TypeError, ValueError) as error:
            self._json(HTTPStatus.BAD_REQUEST, {'error': str(error)})
        else:
            self._json(status, data)


def _invalid_constant(value):
    raise ValueError(f'不支持 {value}')


def main():
    parser = ArgumentParser(description='启动中文规划联调网页。')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--records-dir', type=Path, default=Path('sessions'))
    parser.add_argument('--endpoint', help='模型服务 HTTP(S) 地址，例如 http://127.0.0.1:8003/v1')
    parser.add_argument('--query-limit', type=int, default=3)
    args = parser.parse_args()
    store = SessionStore(args.records_dir, args.endpoint, args.query_limit)
    with ThreadingHTTPServer(('127.0.0.1', args.port), ConsoleHandler) as server:
        server.store = store
        print(f'中文联调网页 http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
