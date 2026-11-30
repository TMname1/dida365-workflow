"""一次性 OAuth 授权，把 refresh_token 落到 data/token.json。

用法：
    uv run python src/server/scripts/dida_auth.py

会打印授权链接，浏览器同意后把整条回调 URL 粘回来即可。
也可以用 --server 起一个临时回调服务自动接管（需把 .env 里的
DIDA_REDIRECT_URI 指向同一端口）。
"""

from __future__ import annotations

import argparse
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

SERVER_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER_ROOT))

from app.config import get_settings  # noqa: E402
from app.dida import token_store  # noqa: E402
from app.dida.client import build_authorize_url  # noqa: E402
from app.dida.oauth import exchange_code  # noqa: E402


def _extract_code(text: str) -> str:
    text = text.strip()
    if text.startswith("http"):
        query = parse_qs(urlparse(text).query)
        return (query.get("code") or [""])[0]
    return text


def _run_callback_server(port: int) -> str:
    holder: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            code = (parse_qs(urlparse(self.path).query).get("code") or [""])[0]
            holder["code"] = code
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h3>授权完成，可以关闭此页面</h3>".encode())
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *args) -> None:
            return

    server = HTTPServer(("127.0.0.1", port), Handler)
    print(f"等待回调：http://127.0.0.1:{port}/ ...")
    server.serve_forever()
    return holder.get("code", "")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--code", help="直接传入授权码或回调 URL")
    parser.add_argument("--server", action="store_true", help="起临时回调服务器")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    settings = get_settings()
    if not settings.dida_configured:
        print("✗ 请先在仓库根目录 .env 配置 DIDA_CLIENT_ID / DIDA_CLIENT_SECRET")
        return 1

    url = build_authorize_url()
    print("\n1) 在浏览器打开下面的链接并同意授权：\n")
    print(url)
    print(f"\n   回调地址需为：{settings.dida_redirect_uri}")

    if args.code:
        code = _extract_code(args.code)
    elif args.server:
        code = _run_callback_server(args.port)
    else:
        code = _extract_code(input("\n2) 授权后把浏览器地址栏整条 URL 粘到这里：\n> "))

    if not code:
        print("✗ 没有拿到 code")
        return 1

    token = exchange_code(code)
    token_store.save(token)
    print("\n✓ 授权成功")
    print(f"   access_token: {token.access_token[:8]}… (长度 {len(token.access_token)})")
    has_refresh = "已保存" if token.refresh_token else "缺失（access_token 仍可用一段时间）"
    print(f"   refresh_token: {has_refresh}")
    print(f"   落盘位置: {settings.token_path}")
    print("\n下一步：uv run python src/server/scripts/probe_dida.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
