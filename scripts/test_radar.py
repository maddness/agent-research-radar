#!/usr/bin/env python3
"""Проверка сбора на локальном http-сервере: ни одного запроса к настоящим блогам.

Закрывает два режима отказа, которые снаружи выглядят одинаково — «источник ok,
публикаций нет»:

1. anti-bot заглушка (HTTP 403 с телом, или HTTP 200 без единой ссылки) —
   должна попадать в sources_failed, а не в тишину;
2. пост, уехавший 308-редиректом на другой хост — метаданные чужой страницы
   не должны затирать дату из индекса.

Запуск:
    python3 scripts/test_radar.py
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import radar  # noqa: E402

PORT = 8731
SINCE, UNTIL = dt.date(2026, 7, 20), dt.date(2026, 7, 26)

CHALLENGE = "<html><body>" + ("Just a moment, checking your browser. " * 900) + "</body></html>"
INDEX = '<html><body><a href="/blog/real-post">Real post</a> <span>2026-07-22</span></body></html>'
OFFSITE_PAGE = ("<html><head><meta property=\"og:title\" content=\"Docs page\"></head>"
                "<body><p>Updated 2026-07-17</p></body></html>")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code: int, body: bytes = b"", location: str | None = None):
        self.send_response(code)
        if location:
            self.send_header("Location", location)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/blocked"):          # заглушка anti-bot: 403 + тело
            self._send(403, CHALLENGE.encode())
        elif self.path.startswith("/stub"):           # заглушка с честным HTTP 200
            self._send(200, b"<html><body>Enable JavaScript</body></html>")
        elif self.path.startswith("/index"):
            self._send(200, INDEX.encode())
        elif self.path.startswith("/blog/real-post"):  # пост уехал на другой хост
            self._send(308, location=f"http://localhost:{PORT}/docs/best-practices")
        elif self.path.startswith("/docs/"):
            self._send(200, OFFSITE_PAGE.encode())
        else:
            self._send(404)


FAILED: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("  PASS  " if ok else "  FAIL  ") + name + ("" if ok else f"   -> {detail}"))
    if not ok:
        FAILED.append(name)


def source(sid: str, path: str, **extra) -> dict:
    base = f"http://127.0.0.1:{PORT}"
    src = {"id": sid, "name": sid, "tier": 1, "kind": "html", "base": base,
           "index_url": base + path, "link_pattern": "/blog/[a-z0-9-]{3,}"}
    src.update(extra)
    return src


def main() -> int:
    server = HTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        print("\n1. Источник отдаёт HTTP 403 с телом заглушки")
        r = radar.collect_source(source("blocked", "/blocked"), SINCE, UNTIL, False)
        check("403 уходит в sources_failed, а не в тишину", bool(r["error"]), r["error"])
        check("код ответа виден в тексте ошибки", "403" in (r["error"] or ""), r["error"])

        print("\n2. Заглушка с HTTP 200: на индексе ни одной ссылки")
        r = radar.collect_source(source("stub", "/stub"), SINCE, UNTIL, False)
        check("пустой разбор индекса помечен как сбой", bool(r["error"]), r["error"])

        print("\n3. Пост 308-редиректит на другой хост")
        r = radar.collect_source(source("moved", "/index", verify="jsonld"), SINCE, UNTIL, False)
        check("источник собрался без ошибки", not r["error"], r["error"])
        item = r["items"][0] if r["items"] else {}
        check("дата из индекса не затёрта датой чужой страницы",
              item.get("date") == "2026-07-22",
              f"date={item.get('date')} date_source={item.get('date_source')}")
        check("редирект зафиксирован в записи", "redirected_offsite" in item, item)
        check("заголовок чужой страницы не подставлен", item.get("title") != "Docs page",
              item.get("title"))

        print("\n4. Регрессия: обычный источник по-прежнему собирается")
        r = radar.collect_source(source("plain", "/index"), SINCE, UNTIL, False)
        check("пост в окне найден", len(r["items"]) == 1 and not r["error"],
              f"items={len(r['items'])} error={r['error']}")
    finally:
        server.shutdown()

    print("\n" + ("все проверки зелёные" if not FAILED else f"провалено: {FAILED}"))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
