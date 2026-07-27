#!/usr/bin/env python3
"""Коллектор радара публикаций: собирает кандидатов из RSS-фидов и HTML-индексов
блогов AI-лабораторий и продуктовых команд, фильтрует по окну дат, режет уже
виденное и отдаёт JSON для дальнейшей триажной работы агента.

Только stdlib. Ничего не пишет в сеть, только GET.

Использование:
    radar.py collect [--since YYYY-MM-DD] [--until YYYY-MM-DD]
                     [--tier N] [--source ID[,ID...]] [--all] [--json PATH]
    radar.py sources
    radar.py seen --add URL[,URL...] | --clear | --list
    radar.py check          # health-check источников: что живо, что отвалилось

Окно по умолчанию: понедельник .. последнее наступившее воскресенье.
В воскресенье берётся текущая неделя, в остальные дни — предыдущая.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import gzip
import io
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCES_PATH = os.path.join(HERE, "sources.json")


def resolve_state_dir() -> str:
    """Каталог seen-состояния: явный override, затем каталог активного агента."""
    configured = os.environ.get("AGENT_RESEARCH_RADAR_STATE_DIR")
    if configured:
        return os.path.abspath(os.path.expanduser(configured))

    codex_home = os.environ.get("CODEX_HOME")
    default_codex_home = os.path.realpath(os.path.expanduser("~/.codex"))
    installed_under_codex = os.path.realpath(HERE).startswith(default_codex_home + os.sep)
    if codex_home or installed_under_codex:
        root = os.path.abspath(os.path.expanduser(codex_home or default_codex_home))
        return os.path.join(root, "agent-research-radar")

    claude_home = os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")
    return os.path.join(os.path.abspath(os.path.expanduser(claude_home)),
                        "agent-research-radar")


STATE_DIR = resolve_state_dir()
SEEN_PATH = os.path.join(STATE_DIR, "seen.json")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 " \
     "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
TIMEOUT = 30
MAX_VERIFY = 40  # предохранитель: сколько страниц постов добираем на источник


# --------------------------------------------------------------------------- net

def fetch(url: str) -> str:
    """GET с распаковкой. Часть CDN (claude.com) отдаёт HTTP 103 Early Hints,
    на которых urllib падает — для таких хостов подстраховываемся curl."""
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "en-US,en;q=0.9",
        })
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read()
            enc = (resp.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip":
            raw = gzip.GzipFile(fileobj=io.BytesIO(raw)).read()
        elif enc == "deflate":
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        return raw.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return fetch_curl(url)


def fetch_curl(url: str) -> str:
    out = subprocess.run(
        ["curl", "-sS", "--compressed", "-L", "--max-time", str(TIMEOUT),
         "-A", UA, url],
        capture_output=True, check=True)
    return out.stdout.decode("utf-8", errors="replace")


# -------------------------------------------------------------------------- dates

MONTHS = {m.lower(): i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
MONTHS.update({m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"], 1)})

DATE_PATTERNS = [
    # 2026-07-24 / 2026-07-24T12:00:00Z — без \b на хвосте, иначе ломается на "25T22"
    (re.compile(r"(?<!\d)(20\d\d)-(\d{2})-(\d{2})(?!\d)"),
     lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    # Jul 24, 2026 / July 24, 2026
    (re.compile(r"\b([A-Z][a-z]{2,8})\.?\s+(\d{1,2}),\s*(20\d\d)\b"),
     lambda m: (int(m[3]), MONTHS.get(m[1].lower(), 0), int(m[2]))),
    # 24 Jul 2026 (RFC822: Fri, 24 Jul 2026 ...)
    (re.compile(r"\b(\d{1,2})\s+([A-Z][a-z]{2})\s+(20\d\d)\b"),
     lambda m: (int(m[3]), MONTHS.get(m[2].lower(), 0), int(m[1]))),
    # 07.24.26 (Cognition)
    (re.compile(r"(?<!\d)(\d{2})\.(\d{2})\.(\d{2})(?!\d)"),
     lambda m: (2000 + int(m[3]), int(m[1]), int(m[2]))),
]


def parse_date(text: str):
    """Первая распознанная дата в строке -> date | None."""
    for rx, conv in DATE_PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        try:
            y, mo, d = conv(m)
            if mo and 1 <= mo <= 12 and 1 <= d <= 31:
                return dt.date(y, mo, d)
        except (ValueError, KeyError):
            continue
    return None


def default_window(today: dt.date | None = None):
    """Неделя, заканчивающаяся последним наступившим воскресеньем."""
    today = today or dt.date.today()
    days_since_sunday = (today.weekday() + 1) % 7
    sunday = today - dt.timedelta(days=days_since_sunday)
    monday = sunday - dt.timedelta(days=6)
    return monday, sunday


# ------------------------------------------------------------------------- parsing

TAG_RX = re.compile(r"<[^>]+>")
WS_RX = re.compile(r"\s+")


def untag(s: str) -> str:
    s = TAG_RX.sub(" ", s)
    for a, b in (("&amp;", "&"), ("&#39;", "'"), ("&apos;", "'"), ("&quot;", '"'),
                 ("&nbsp;", " "), ("&lt;", "<"), ("&gt;", ">"), ("&#x27;", "'"),
                 ("&hellip;", "…"), ("&mdash;", "—"), ("&ndash;", "–")):
        s = s.replace(a, b)
    return WS_RX.sub(" ", s).strip()


def parse_rss(xml: str, source: dict) -> list[dict]:
    items = [m.group(0) for m in
             re.finditer(r"<(item|entry)\b.*?</\1>", xml, re.S | re.I)]
    out = []
    for it in items:
        link = ""
        m = re.search(r"<link[^>]*\bhref=[\"']([^\"']+)", it, re.I)
        if m:
            link = m.group(1)
        else:
            m = re.search(r"<link[^>]*>(.*?)</link>", it, re.S | re.I)
            if m:
                link = untag(m.group(1))
        m = re.search(r"<title[^>]*>(.*?)</title>", it, re.S | re.I)
        title = untag(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))) if m else ""
        date = None
        for tag in ("pubDate", "published", "updated", "dc:date", "date"):
            m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", it, re.S | re.I)
            if m:
                date = parse_date(untag(m.group(1)))
                if date:
                    break
        if link:
            out.append({"url": link.strip(), "title": title, "date": date})
    return out


def parse_html_index(html: str, source: dict) -> list[dict]:
    """Индексная страница без фида: собираем ссылки на посты и цепляем к каждой
    ближайшую дату в пределах карточки. Заголовок берём из текста ссылки, а если
    его нет — из слага; точный заголовок потом уточняет verify_jsonld."""
    pattern = source.get("link_pattern")
    if not pattern:
        return []
    base = source.get("base", "")
    link_rx = re.compile(pattern)
    date_positions = []
    for rx, conv in DATE_PATTERNS:
        for m in rx.finditer(html):
            try:
                y, mo, d = conv(m)
                if mo and 1 <= mo <= 12 and 1 <= d <= 31:
                    date_positions.append((m.start(), dt.date(y, mo, d)))
            except (ValueError, KeyError):
                continue
    date_positions.sort()

    best: dict[str, dict] = {}
    for m in link_rx.finditer(html):
        path = m.group(0)
        if re.search(r"\.(png|jpg|jpeg|svg|webp|css|js|xml)$", path):
            continue
        url = path if path.startswith("http") else base + path
        # ближайшая дата в пределах ±2500 символов — в карточных вёрстках дата и
        # ссылка всегда рядом
        near, dist = None, 10 ** 9
        for pos, d in date_positions:
            dd = abs(pos - m.start())
            if dd < dist:
                near, dist = d, dd
        if dist > 2500:
            near = None
        title = slug_title(url)
        prev = best.get(url)
        # для одного url оставляем вариант с датой и с минимальной дистанцией
        if prev is None or (near and (prev["date"] is None or dist < prev["_dist"])):
            best[url] = {"url": url, "title": title, "date": near, "_dist": dist}
    return [{k: v for k, v in it.items() if k != "_dist"} for it in best.values()]


def slug_title(url: str) -> str:
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    return slug.replace("-", " ").strip()


TRACKING_QUERY_KEYS = {"fbclid", "gclid", "mc_cid", "mc_eid"}


def canonicalize_url(url: str) -> str:
    """Каноничный URL для дедупа: без fragment, tracking-параметров и хвостового slash."""
    raw = url.strip()
    if not raw:
        return raw
    parts = urllib.parse.urlsplit(raw)
    path = parts.path or "/"
    if path != "/":
        path = path.rstrip("/")
    query = urllib.parse.urlencode([
        (key, value)
        for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_QUERY_KEYS
    ], doseq=True)
    return urllib.parse.urlunsplit((
        parts.scheme.lower(), parts.netloc.lower(), path, query, ""
    ))


JSONLD_TITLE_RX = re.compile(r'"headline"\s*:\s*"([^"]{4,300})"')
OGTITLE_RX = re.compile(r'property="og:title"\s+content="([^"]{4,300})"')
OGTITLE_RX2 = re.compile(r'content="([^"]{4,300})"\s+property="og:title"')
DATE_META_RXS = [
    re.compile(r'"datePublished"\s*:\s*\\?"([^"\\]{4,40})'),
    re.compile(r'article:published_time\\?"[^>]{0,30}?content=\\?"([^"\\]{4,40})'),
    re.compile(r'"(?:publishedAt|publishDate|firstPublishedAt|published)"\s*:\s*\\?"([^"\\]{4,40})'),
]


def verify_jsonld(item: dict) -> dict:
    """Добираем точный заголовок и дату со страницы поста."""
    try:
        html = fetch(item["url"])
    except Exception as e:  # noqa: BLE001 — сеть, любой сбой не должен валить прогон
        item["verify_error"] = f"{type(e).__name__}: {e}"
        return item
    for rx in (JSONLD_TITLE_RX, OGTITLE_RX, OGTITLE_RX2):
        m = rx.search(html)
        if m:
            item["title"] = untag(m.group(1)).replace(" · Cursor", "").strip()
            break
    for rx in DATE_META_RXS:
        m = rx.search(html)
        if m:
            d = parse_date(m.group(1))
            if d:
                item["date"] = d
                item["date_source"] = "post-meta"
                break
    else:
        # Ни JSON-LD, ни og-мет: у некоторых блогов (developers.openai.com) дата
        # живёт только в тексте страницы. Берём первую распознанную и помечаем
        # как слабую — агент при сомнении перепроверяет глазами.
        d = parse_date(html)
        if d and dt.date(2023, 1, 1) <= d <= dt.date.today() + dt.timedelta(days=2):
            item["date"] = d
            item["date_source"] = "page-text (слабая)"
    # аннотация: первый содержательный абзац — агенту хватит для триажа
    m = re.search(r'(?:name|property)="(?:description|og:description)"\s+content="([^"]{20,400})"', html)
    if m:
        item["blurb"] = untag(m.group(1))
    return item


# ---------------------------------------------------------------------------- state

def load_seen() -> dict:
    try:
        with open(SEEN_PATH, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {"urls": {}}
    urls = raw.get("urls", {}) if isinstance(raw, dict) else {}
    if not isinstance(urls, dict):
        return {"urls": {}}
    normalized = {}
    for url, shown_at in urls.items():
        canonical = canonicalize_url(url)
        if canonical:
            normalized[canonical] = max(str(shown_at), normalized.get(canonical, ""))
    return {"urls": normalized}


def save_seen(state: dict) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    normalized = {}
    for url, shown_at in state.get("urls", {}).items():
        canonical = canonicalize_url(url)
        if canonical:
            normalized[canonical] = max(str(shown_at), normalized.get(canonical, ""))
    with open(SEEN_PATH, "w", encoding="utf-8") as f:
        json.dump({"urls": normalized}, f, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------------- collect

def load_sources() -> list[dict]:
    with open(SOURCES_PATH, encoding="utf-8") as f:
        return json.load(f)["sources"]


def collect_source(source: dict, since: dt.date, until: dt.date,
                   ignore_window: bool) -> dict:
    result = {"id": source["id"], "name": source["name"], "tier": source.get("tier", 3),
              "items": [], "error": None, "raw_count": 0}
    try:
        body = fetch(source["index_url"])
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{type(e).__name__}: {e}"
        return result

    items = parse_rss(body, source) if source["kind"] == "rss" else parse_html_index(body, source)
    result["raw_count"] = len(items)

    def in_window(d):
        return d is not None and since <= d <= until

    if source.get("verify") == "jsonld":
        if ignore_window:
            # --all обещает весь индекс, поэтому не режем его текущим окном и MAX_VERIFY.
            todo = items
        else:
            # Добираем точную дату для попавших в окно и недатированных записей.
            undated = [i for i in items if i["date"] is None][:MAX_VERIFY]
            dated = [i for i in items if in_window(i["date"])]
            todo = (dated + undated)[:MAX_VERIFY]
        if todo:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                todo = list(ex.map(verify_jsonld, todo))
        items = todo

    keep = items if ignore_window else [i for i in items if in_window(i["date"])]
    keep.sort(key=lambda i: (i["date"] or dt.date(1970, 1, 1)), reverse=True)
    for i in keep:
        i["source"] = source["id"]
        i["source_name"] = source["name"]
        i["tier"] = source.get("tier", 3)
        if isinstance(i.get("date"), dt.date):
            i["date"] = i["date"].isoformat()
    result["items"] = keep
    return result


def cmd_collect(args) -> int:
    sources = load_sources()
    if args.source:
        wanted = {s.strip() for s in args.source.split(",")}
        sources = [s for s in sources if s["id"] in wanted]
    elif args.tier:
        sources = [s for s in sources if s.get("tier", 3) <= args.tier]

    since, until = default_window()
    if args.since:
        since = dt.date.fromisoformat(args.since)
    if args.until:
        until = dt.date.fromisoformat(args.until)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(
            lambda s: collect_source(s, since, until, args.all), sources))

    seen = load_seen()
    items, fresh = [], []
    for r in results:
        for it in r["items"]:
            it["seen_before"] = canonicalize_url(it["url"]) in seen["urls"]
            items.append(it)
            if not it["seen_before"]:
                fresh.append(it)

    items.sort(key=lambda i: (i.get("date") or "", -i.get("tier", 3)), reverse=True)
    payload = {
        "window": {"since": since.isoformat(), "until": until.isoformat()},
        "generated_for_date": dt.date.today().isoformat(),
        "sources_ok": [r["id"] for r in results if not r["error"]],
        "sources_failed": {r["id"]: r["error"] for r in results if r["error"]},
        "counts": {"total": len(items), "unseen": len(fresh)},
        "items": items,
    }
    out = json.dumps(payload, ensure_ascii=False, indent=1)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(out)
        print(f"{len(items)} кандидатов ({len(fresh)} новых) -> {args.json}")
        if payload["sources_failed"]:
            print("отвалились:", ", ".join(payload["sources_failed"]))
    else:
        print(out)
    return 0


def cmd_sources(_args) -> int:
    for s in load_sources():
        print(f"[tier {s.get('tier', 3)}] {s['id']:24s} {s['kind']:4s} {s['index_url']}")
    return 0


def cmd_check(_args) -> int:
    sources = load_sources()
    since = dt.date.today() - dt.timedelta(days=60)
    until = dt.date.today() + dt.timedelta(days=1)

    def one(s):
        r = collect_source(s, since, until, False)
        return r

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for r in ex.map(one, sources):
            status = "ERR " if r["error"] else "ok  "
            extra = r["error"] or f"raw={r['raw_count']} in60d={len(r['items'])}"
            print(f"{status} {r['id']:24s} {extra}")
    return 0


def cmd_seen(args) -> int:
    state = load_seen()
    if args.clear:
        save_seen({"urls": {}})
        print("seen очищен")
    elif args.add:
        today = dt.date.today().isoformat()
        for u in args.add.split(","):
            u = canonicalize_url(u)
            if u:
                state["urls"][u] = today
        save_seen(state)
        print(f"добавлено, всего в seen: {len(state['urls'])}")
    else:
        for u, d in sorted(state["urls"].items(), key=lambda kv: kv[1], reverse=True):
            print(f"{d}  {u}")
        print(f"-- всего {len(state['urls'])}", file=sys.stderr)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Радар публикаций про AI-агентов")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", help="собрать кандидатов за окно")
    c.add_argument("--since")
    c.add_argument("--until")
    c.add_argument("--tier", type=int, help="только источники до этого tier включительно")
    c.add_argument("--source", help="id источников через запятую")
    c.add_argument("--all", action="store_true", help="не фильтровать по окну дат")
    c.add_argument("--json", help="записать результат в файл")
    c.set_defaults(func=cmd_collect)

    s = sub.add_parser("sources", help="список источников")
    s.set_defaults(func=cmd_sources)

    k = sub.add_parser("check", help="health-check источников")
    k.set_defaults(func=cmd_check)

    sn = sub.add_parser("seen", help="состояние дедупликации")
    sn.add_argument("--add")
    sn.add_argument("--clear", action="store_true")
    sn.add_argument("--list", action="store_true")
    sn.set_defaults(func=cmd_seen)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
