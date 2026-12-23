#!/usr/bin/env python3
"""Collects the morning 'stocks to watch' articles from 4 sites, keeps the
NSE F&O stocks mentioned in each, and writes docs/data/YYYY-MM-DD.json."""
import csv, io, json, re, datetime as dt
from pathlib import Path
from urllib.parse import quote_plus

import feedparser, requests
from bs4 import BeautifulSoup

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ROOT = Path(__file__).parent
DATA = ROOT / "docs" / "data"
FNO_CACHE = ROOT / "fno_cache.json"
FNO_URL = "https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
DAYS_BACK = 2

# "feeds": add a site's own RSS URL here if you find one; it is tried before the Google News fallback.
SOURCES = {
    "NDTV Profit":  {"domain": "ndtvprofit.com",     "feeds": []},
    "CNBC-TV18":    {"domain": "cnbctv18.com",       "feeds": []},
    "Moneycontrol": {"domain": "moneycontrol.com",   "feeds": []},
    "Zee Business": {"domain": "zeebiz.com",         "feeds": []},
    "Business Standard": {"domain": "business-standard.com", "feeds": [
        "https://www.business-standard.com/rss/markets-106.rss",
        "https://www.business-standard.com/rss/latest.rss"]},
    "Economic Times": {"domain": "economictimes.indiatimes.com", "feeds": [
        "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
        "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms"]},
}
WATCH_RX = re.compile(r"^\s*(?:today'?s\s+|top\s+|key\s+|\d+\s+)?(?:stocks?|shares?)\s+(?:to\s+watch|in\s+focus|in\s+(?:the\s+)?news)\b", re.I)
TOPIC_RX = re.compile(r"stocks? to watch|stocks? in focus|F&O|F&amp;O|F and O|\bNSE\b|Nifty|open interest|\bOI\b|futures|options|derivative|"
                      r"long build|short build|short cover|ban period|lot size|expiry|India VIX", re.I)
MAX_NEWS_PER_SOURCE_PER_DAY = 25
# Stock-quote and price pages (not news) that happen to contain "F&O" or "NSE" in the title.
JUNK_RX = re.compile(r"share price|stock price|live quotes?|forecast news|bids? offers?|buy/sell|stock quote|historical prices", re.I)

# Short forms the articles use that don't match the official company name.
ALIASES = {
    "HDFCBANK": ["HDFC Bk"], "RELIANCE": ["RIL", "Reliance"], "BHARTIARTL": ["Airtel"],
    "TATAMOTORS": ["TaMo"], "SBIN": ["SBI"], "LT": ["L&T", "Larsen"], "INFY": ["Infy"],
    "HINDUNILVR": ["HUL"], "ADANIENT": ["Adani Ent"], "KOTAKBANK": ["Kotak Bank", "Kotak Mahindra"],
    "TECHM": ["Tech M"], "DRREDDY": ["Dr Reddy"], "IDEA": ["Voda Idea", "Vodafone Idea"],
    "JIOFIN": ["JFS", "Jio Financial"], "BANDHANBNK": ["Bandhan Bk"], "LICI": ["LIC"],
    "M&M": ["Mahindra & Mahindra"], "ETERNAL": ["Zomato"], "BAJAJ-AUTO": ["Bajaj Auto"],
    "SUNPHARMA": ["Sun Pharma"], "TATASTEEL": ["Tata Steel"], "ONGC": ["ONGC"],
}
_CTX = r"(?:ltd|limited|shares?|stock|share price|q[1-4]|results?|rallies|surges|jumps|falls|slumps)(?![a-z0-9&])"
CONTEXT_ONLY = {"BSE": r"(?<![a-z0-9&])bse " + _CTX, "MCX": r"(?<![a-z0-9&])mcx " + _CTX}
INDEX_SYMBOLS = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"}


def norm(s):
    return re.sub(r"[^a-z0-9&]+", " ", s.lower().replace("&amp;", "&")).strip()


def load_fno():
    """{symbol: company name} from NSE's F&O lot-size file, cached for fallback."""
    try:
        r = requests.get(FNO_URL, headers=UA, timeout=30)
        r.raise_for_status()
        fno = {}
        for row in csv.reader(io.StringIO(r.text)):
            if len(row) < 2:
                continue
            name, sym = row[0].strip(), row[1].strip()
            if not sym or sym.upper() == "SYMBOL" or sym in INDEX_SYMBOLS:
                continue
            fno[sym] = name
        if len(fno) > 100:
            FNO_CACHE.write_text(json.dumps(fno, indent=1))
            return fno
    except Exception as e:
        print("F&O list download failed:", e)
    if FNO_CACHE.exists():
        print("Using cached F&O list")
        return json.loads(FNO_CACHE.read_text())
    raise SystemExit("No F&O list available (download failed and no cache).")


def build_matchers(fno):
    drop = re.compile(r"\b(limited|ltd|company|corporation|corp|co|inc)\b")
    out = []
    for sym, name in fno.items():
        pats = {drop.sub(" ", norm(name))}
        pats = {re.sub(r"\s+", " ", p).strip() for p in pats}
        pats |= {norm(a) for a in ALIASES.get(sym, [])}
        pats = {p for p in pats if len(p) >= 4 or p in {norm(a) for a in ALIASES.get(sym, [])}}
        rx = None
        if pats:
            rx = re.compile("|".join(r"(?<![a-z0-9&])" + re.escape(p) + r"(?![a-z0-9&])"
                                     for p in sorted(pats, key=len, reverse=True)))
        sym_rx = re.compile(r"(?<![A-Za-z0-9&])" + re.escape(sym) + r"(?![A-Za-z0-9&])") if len(sym) >= 3 else None
        if sym in CONTEXT_ONLY:
            rx, sym_rx = re.compile(CONTEXT_ONLY[sym]), None
        out.append((sym, name, rx, sym_rx))
    return out


def find_fno(text, matchers):
    n = norm(text)
    hits = []
    for sym, name, rx, sym_rx in matchers:
        if (rx and rx.search(n)) or (sym_rx and sym_rx.search(text)):
            hits.append({"symbol": sym, "name": name.title()})
    return hits


def clean(r):
    """Re-apply the current rules to a saved record."""
    r["kind"] = "watch" if WATCH_RX.search(r["title"]) else "news"
    ctx_title = norm(r["title"])
    r["fno"] = [f for f in r.get("fno", [])
                if f["symbol"] not in CONTEXT_ONLY or re.search(CONTEXT_ONLY[f["symbol"]], ctx_title)]
    return r


def feed_urls(cfg):
    d, w = cfg["domain"], f"when:{DAYS_BACK + 1}d"
    queries = [f'"stocks to watch" site:{d} {w}',
               f'(F&O OR NSE OR Nifty OR "open interest" OR "F&O ban") site:{d} {w}']
    google = [f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en" for q in queries]
    return cfg["feeds"] + google


def article_text(url):
    """Best effort: returns (body text, final url). Falls back to ('', url)."""
    try:
        r = requests.get(url, headers=UA, timeout=20, allow_redirects=True)
        if "news.google.com" in r.url or r.status_code != 200:
            return "", url
        soup = BeautifulSoup(r.text, "html.parser")
        root = soup.find("article") or soup.find("main") or soup
        text = " ".join(t.get_text(" ", strip=True) for t in root.find_all(["p", "li", "h2", "h3"]))
        return text[:8000], r.url
    except Exception:
        return "", url


def main():
    fno = load_fno()
    matchers = build_matchers(fno)
    print(f"{len(fno)} F&O stocks loaded")
    cutoff = dt.datetime.now(IST).date() - dt.timedelta(days=DAYS_BACK)
    by_date = {}

    for source, cfg in SOURCES.items():
        found = {"watch": 0, "news": 0}
        raw = 0
        for url in feed_urls(cfg):
            try:
                feed = feedparser.parse(url, agent=UA["User-Agent"])
            except Exception as e:
                print(f"[{source}] feed error: {e}")
                continue
            raw += len(feed.entries)
            print(f"  [{source}] {url[:75]} -> {len(feed.entries)} entries")
            if not feed.entries:
                print(f"[{source}] empty feed (status {feed.get('status', '?')}, {feed.get('bozo_exception', 'no error')})")
            for idx, e in enumerate(feed.entries):
                raw_title = e.get("title", "")
                # Google News adds " - Site name" at the end; the sites' own feeds do not.
                title = (re.sub(r"\s+-\s+[^-]+$", "", raw_title) if "news.google.com" in url else raw_title).strip()
                if not title or not e.get("published_parsed") or JUNK_RX.search(title):
                    continue
                kind = "watch" if WATCH_RX.search(title) else "news"
                title_hits = find_fno(title, matchers)
                if kind == "news" and not (TOPIC_RX.search(title) or title_hits):
                    continue
                pub = dt.datetime(*e.published_parsed[:6], tzinfo=dt.timezone.utc).astimezone(IST)
                if pub.date() < cutoff:
                    continue
                body, final_url = ("", e.link)
                if kind == "watch":
                    body, final_url = article_text(e.link)
                hits = find_fno(title + " . " + body, matchers) if body else title_hits
                rec = {"source": source, "kind": kind, "title": title, "url": final_url,
                       "published": pub.isoformat(timespec="minutes"),
                       "fno": hits, "read_body": bool(body), "rank": idx}
                bucket = by_date.setdefault(pub.date().isoformat(), {})
                if (source, norm(title)) not in bucket:
                    found[kind] += 1
                bucket[(source, norm(title))] = rec
        print(f"[{source}] feeds returned {raw} entries -> kept {found['watch']} stocks-to-watch, {found['news']} news"
              + ("  <-- check this source" if not (found['watch'] or found['news']) else ""))

    DATA.mkdir(parents=True, exist_ok=True)
    existing = {p.stem for p in DATA.glob("????-??-??.json")}
    for day in set(by_date) | existing:
        f = DATA / f"{day}.json"
        old = json.loads(f.read_text()) if f.exists() else []
        merged = {(r["source"], norm(r["title"])): clean(r) for r in old if not JUNK_RX.search(r["title"])}
        merged.update(by_date.get(day, {}))
        rows = sorted(merged.values(), key=lambda r: r["published"], reverse=True)
        keep, news_count = [], {}
        for r in rows:
            if r.get("kind") == "news":
                n = news_count[r["source"]] = news_count.get(r["source"], 0) + 1
                if n > MAX_NEWS_PER_SOURCE_PER_DAY:
                    continue
            keep.append(r)
        f.write_text(json.dumps(keep, indent=1))
    days = sorted((p.stem for p in DATA.glob("????-??-??.json")), reverse=True)
    (ROOT / "docs" / "index.json").write_text(json.dumps(days))
    (ROOT / "docs" / "meta.json").write_text(json.dumps({"updated": dt.datetime.now(IST).isoformat(timespec="minutes")}))
    print("Days available:", days[:5])


if __name__ == "__main__":
    main()
