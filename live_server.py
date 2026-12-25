#!/usr/bin/env python3
"""live_server.py — 人狼ライブ観戦用の小さな HTTP サーバー（標準ライブラリのみ）。

SPDX-License-Identifier: Apache-2.0

配信するもの:
  /                 -> live.html（live/live.html を優先、無ければ <root>/live.html）
  /state.json       -> live/state.json（無ければ 404 と {"status": "none"}）
  /live/<ファイル>   -> live/ の中のファイル
  /characters/<ファイル> -> characters/ の中の画像（webp/png/jpg/jpeg/gif）
それ以外は 404。フォルダ一覧は出さない。全応答にキャッシュ無効化ヘッダを付ける。

使い方:
  python3 live_server.py                # 127.0.0.1:8899
  python3 live_server.py 9000           # ポートだけ変える
  python3 live_server.py --port 9000 --host 0.0.0.0   # 他の端末から見る場合
"""
from __future__ import annotations

import argparse
import http.server
import json
import mimetypes
import os
import sys
import urllib.parse

DEFAULT_PORT = 8899
IMAGE_EXT = {".webp", ".png", ".jpg", ".jpeg", ".gif"}
NO_CACHE = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}

mimetypes.add_type("image/webp", ".webp")


def safe_join(base: str, rel: str) -> str | None:
    """base の外に出るパス（.. や絶対パス、シンボリックリンク経由）を拒む。"""
    base_real = os.path.realpath(base)
    target = os.path.realpath(os.path.join(base_real, rel))
    if target == base_real or not target.startswith(base_real + os.sep):
        return None
    return target


def make_handler(root: str, live_dir: str, characters_dir: str, html_path: str | None):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "werewolf-live/1"

        def log_message(self, fmt, *args):  # state.json のポーリングで端末が埋まらないよう静かに
            if getattr(self, "_status", 200) >= 400:
                sys.stderr.write("[live_server] %s - %s\n" % (self.address_string(), fmt % args))

        def _send(self, status: int, body: bytes, ctype: str, head_only: bool):
            self._status = status
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            for k, v in NO_CACHE.items():
                self.send_header(k, v)
            self.end_headers()
            if not head_only:
                self.wfile.write(body)

        def _not_found(self, head_only, json_body=False):
            if json_body:
                body = json.dumps({"status": "none"}).encode()
                self._send(404, body, "application/json; charset=utf-8", head_only)
            else:
                self._send(404, "見つかりません\n".encode(), "text/plain; charset=utf-8", head_only)

        def _file(self, path: str | None, head_only: bool, json_404=False):
            if not path or not os.path.isfile(path):
                return self._not_found(head_only, json_404)
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                return self._not_found(head_only, json_404)
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype == "application/json":
                ctype += "; charset=utf-8"
            self._send(200, body, ctype, head_only)

        def _html(self, path: str | None, head_only: bool):
            # 環境変数 WEREWOLF_SCENARIO（village / island）を live.html の data-scenario に埋める。
            # 未設定・不明な値なら何もしない（live.html 側の既定＝村版。state.json の scenario が来れば自動で切り替わる）。
            scenario = (os.environ.get("WEREWOLF_SCENARIO") or "").strip().lower()
            if scenario not in ("village", "island") or not path or not os.path.isfile(path):
                return self._file(path, head_only)
            try:
                with open(path, "rb") as f:
                    body = f.read()
            except OSError:
                return self._not_found(head_only)
            body = body.replace(b'data-scenario=""', f'data-scenario="{scenario}"'.encode(), 1)
            self._send(200, body, "text/html; charset=utf-8", head_only)

        def _route(self, head_only: bool):
            path = urllib.parse.urlsplit(self.path).path
            path = urllib.parse.unquote(path)
            if path in ("/", "/index.html", "/live.html"):
                return self._html(html_path or find_html(root, live_dir), head_only)
            if path == "/state.json":
                return self._file(os.path.join(live_dir, "state.json"), head_only, json_404=True)
            if path.startswith("/live/"):
                rel = path[len("/live/"):]
                if os.path.basename(rel).startswith("."):   # 書きかけの一時ファイルは出さない
                    return self._not_found(head_only)
                return self._file(safe_join(live_dir, rel), head_only)
            if path.startswith("/characters/"):
                rel = path[len("/characters/"):]
                if os.path.splitext(rel)[1].lower() not in IMAGE_EXT:
                    return self._not_found(head_only)
                return self._file(safe_join(characters_dir, rel), head_only)
            return self._not_found(head_only)

        def do_GET(self):
            self._route(head_only=False)

        def do_HEAD(self):
            self._route(head_only=True)

    return Handler


def find_html(root: str, live_dir: str) -> str | None:
    for cand in (os.path.join(live_dir, "live.html"), os.path.join(root, "live.html")):
        if os.path.isfile(cand):
            return cand
    return None


def build_server(host: str, port: int, root: str, live_dir: str | None = None,
                 characters_dir: str | None = None):
    root = os.path.abspath(root)
    live_dir = os.path.abspath(live_dir or os.path.join(root, "live"))
    characters_dir = os.path.abspath(characters_dir or os.path.join(root, "characters"))
    html = find_html(root, live_dir)
    handler = make_handler(root, live_dir, characters_dir, html)
    httpd = http.server.ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    return httpd, html, live_dir, characters_dir


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="人狼ライブ観戦サーバー")
    ap.add_argument("port_pos", nargs="?", type=int, help="ポート（--port と同じ）")
    ap.add_argument("--port", type=int, default=None, help=f"ポート（既定 {DEFAULT_PORT}）")
    ap.add_argument("--host", default="127.0.0.1",
                    help="待ち受けアドレス（既定 127.0.0.1。他の端末から見るなら 0.0.0.0）")
    ap.add_argument("--root", default=here, help="配布フォルダ（既定: このファイルの場所）")
    ap.add_argument("--live-dir", default=None, help="state.json のあるフォルダ（既定: <root>/live）")
    ap.add_argument("--characters", default=None, help="肖像画フォルダ（既定: <root>/characters）")
    a = ap.parse_args(argv)
    port = a.port if a.port is not None else (a.port_pos or DEFAULT_PORT)
    httpd, html, live_dir, chars = build_server(a.host, port, a.root, a.live_dir, a.characters)
    print(f"[live_server] http://{a.host}:{port}/  live={live_dir}  characters={chars}", flush=True)
    if not html:
        print("[live_server] 注意: live.html が見つかりません（live/ か root に置いてください）",
              file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
