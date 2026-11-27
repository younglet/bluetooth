#!/usr/bin/env python3
"""serve.py —— 起本地服务器（Web Bluetooth 需要 localhost / https）。

    python tools/serve.py            # 默认 8080
    python tools/serve.py --port 9000

浏览器打开 **http://localhost:8080/web/**（Chrome / Edge）。

比 `python -m http.server` 多干一件事：**不发缓存**
（Cache-Control: no-store）。浏览器缓存过的 app.js 曾经让「明明改好了还是报老错误」，
这个服务器直接堵掉这条路。
"""

import argparse
import functools
import http.server
import os
import socketserver
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        super().end_headers()

    def log_message(self, fmt, *args):
        # 只在出错时打印，免得刷屏
        if str(args[1] if len(args) > 1 else '').startswith(('4', '5')):
            sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8080)
    args = ap.parse_args()

    handler = functools.partial(Handler, directory=ROOT)
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(('', args.port), handler) as httpd:
        print('服务目录:', ROOT)
        print('页面地址: http://localhost:%d/web/' % args.port)
        print('（Ctrl+C 停止）')
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('\n已停止')


if __name__ == '__main__':
    main()
