from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote_plus
from urllib.request import Request, urlopen
import json
import re
import html as html_lib

USER_AGENT = "Mozilla/5.0 (compatible; ArabXNG/1.0)"


def fetch_json(url: str, timeout: int = 7):
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, */*"})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def fetch_text(url: str, timeout: int = 7):
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html, */*"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def clean_text(raw: str) -> str:
    no_tags = re.sub(r"<[^>]+>", " ", raw or "")
    unescaped = html_lib.unescape(no_tags)
    return re.sub(r"\s+", " ", unescaped).strip()


def search_ddg(query: str, limit: int = 12):
    out = []
    url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    raw = fetch_text(url)
    blocks = re.findall(r'<div[^>]*class="[^"]*result[^"]*"[^>]*>(.*?)</div>\s*</div>', raw, flags=re.S)
    for blk in blocks:
        m = re.search(r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', blk, flags=re.S)
        if not m:
            continue
        href = html_lib.unescape(m.group(1)).strip()
        if "uddg=" in href:
            qs = parse_qs(urlparse(href).query)
            if "uddg" in qs and qs["uddg"]:
                href = qs["uddg"][0]
        if not href.startswith("http"):
            continue
        title = clean_text(m.group(2)) or href
        sm = re.search(r'<a[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>|<div[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</div>', blk, flags=re.S)
        snippet = clean_text((sm.group(1) if sm and sm.group(1) else (sm.group(2) if sm else "")))
        out.append({"title": title, "url": href, "content": snippet, "engine": "DuckDuckGo"})
        if len(out) >= limit:
            break
    return out


def search_archive(query: str, limit: int = 8):
    out = []
    url = f"https://archive.org/advancedsearch.php?q={quote_plus(query)}&output=json&rows={limit}&page=1"
    data = fetch_json(url)
    for doc in (data.get("response", {}) or {}).get("docs", [])[:limit]:
        ident = doc.get("identifier")
        if ident:
            desc = doc.get("description", "")
            if isinstance(desc, list):
                desc = " ".join(str(x) for x in desc)
            out.append({
                "title": str(doc.get("title") or ident),
                "url": f"https://archive.org/details/{quote_plus(str(ident))}",
                "content": clean_text(str(desc)) or "مادة مفهرسة في الأرشيف المفتوح.",
                "engine": "Archive"
            })
    return out


def search_wikidata(query: str, limit: int = 8):
    out = []
    url = f"https://www.wikidata.org/w/api.php?action=wbsearchentities&search={quote_plus(query)}&language=ar&uselang=ar&limit={limit}&format=json"
    data = fetch_json(url)
    for item in (data.get("search") or [])[:limit]:
        uri = item.get("concepturi")
        if uri:
            out.append({
                "title": str(item.get("label") or item.get("id") or uri),
                "url": uri,
                "content": clean_text(str(item.get("description") or "سجل معرفي مرتبط بالاستعلام.")),
                "engine": "Wikidata"
            })
    return out


def collect_results(query: str, cat: str = "all"):
    tasks = []
    if cat in ("all", "web"):
        tasks.append(search_ddg)
    if cat in ("all", "archive"):
        tasks.append(search_archive)
    if cat in ("all", "knowledge"):
        tasks.append(search_wikidata)

    merged = []
    seen = set()
    for fn in tasks:
        try:
            items = fn(query)
        except Exception:
            items = []
        for item in items:
            u = item.get("url")
            if u and u not in seen:
                seen.add(u)
                merged.append(item)
    return merged


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        q = (qs.get("q") or [""])[0].strip()
        cat = (qs.get("cat") or ["all"])[0].strip() or "all"

        if not q:
            self.send_response(400)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(json.dumps({"error": "missing q", "results": []}, ensure_ascii=False).encode("utf-8"))
            return

        results = collect_results(q, cat)
        body = json.dumps({"query": q, "cat": cat, "results": results}, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)
