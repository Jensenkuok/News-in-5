import os, hashlib, requests, feedparser
from datetime import datetime, timedelta, timezone
from dateutil import parser as dparser
from urllib.parse import quote_plus
from lxml import html
from readability import Document
from sumy.parsers.plaintext import PlaintextParser
from sumy.nlp.tokenizers import Tokenizer 
from sumy.summarizers.text_rank import TextRankSummarizer

# Read from GitHub Actions secrets (do NOT hardcode)
BOT_TOKEN = os.environ["BOT_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

# Asia/Jakarta (WIB = UTC+7)
WIB = timezone(timedelta(hours=7))

# ----- topics for MVP ------
KEYWORDS = [
    "indonesia fintech",
    "\"southeast asia\" fintech",
    "QRIS",
    "indonesia payments",
]
GOOGLE_NEWS_RSS = [
    f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-SG&gl=SG&ceid=SG:en"
    for q in KEYWORDS
]

MAX_ITEMS = 10          # links per day
MAX_CHARS = 3500        # keep under Telegram MarkdownV2 limits
HOURS_BACK = 36         # lookback window

def fetch_text(url, timeout=12):
    try:
        r = requests.get(url, timeout=timeout, headers={"User-Agent":"Mozilla/5.0"})
        r.raise_for_status()
        doc = Document(r.text)
        cleaned = doc.summary(html_partial=True)
        tree = html.fromstring(cleaned)
        text = " ".join(tree.text_content().split())
        return text[:20000]
    except Exception:
        return ""

def summarize(text, sentences=3):
    try:
        parser = PlaintextParser.from_string(text, Tokenizer("english"))
        summarizer = TextRankSummarizer()
        sents = [str(s) for s in summarizer(parser.document, sentences)]
        return " ".join(sents)
    except Exception:
        parts = text.split(". ")
        return ". ".join(parts[:sentences])

def within_window(published):
    if not published:
        return True
    try:
        dt = dparser.parse(published)
        return (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)) <= timedelta(hours=HOURS_BACK)
    except Exception:
        return True

def score_item(title, summary):
    t = (title or "").lower()
    b = (summary or "").lower()
    score = 0
    for kw in ["indonesia","qris","fintech","payments","bank","e-wallet","sea","southeast"]:
        if kw in t: score += 3
        if kw in b: score += 1
    return score

def escape_md_text(s: str) -> str:
    if not s: return ""
    for ch in r"_*[]()~`>#+-=|{}.!":
        s = s.replace(ch, f"\\{ch}")
    return s

def gather_items():
    seen = set()
    items = []
    for rss in GOOGLE_NEWS_RSS:
        feed = feedparser.parse(rss)
        for e in feed.entries:
            url = e.get("link") or ""
            if not url: continue
            k = hashlib.md5(url.encode()).hexdigest()
            if k in seen: continue
            seen.add(k)
            pub = e.get("published", "") or e.get("updated", "")
            if pub and not within_window(pub): continue
            title = (e.get("title","") or "").strip()
            if not title: continue
            body = fetch_text(url)
            if not body: continue
            summ = summarize(body, sentences=3)
            items.append({"title": title, "url": url, "pub": pub, "summary": summ})
    # relevance then recency
    items.sort(key=lambda x: (score_item(x["title"], x["summary"]), x["pub"]), reverse=True)
    return items[:MAX_ITEMS]

def format_digest(items):
    date_str = datetime.now(WIB).strftime("%d %b %Y")
    header = f"*Today’s Brief — Indonesia & SEA Fintech ({escape_md_text(date_str)})*"
    if not items:
        return header + "\n\n_No fresh items found in the last window._"

    bullet_lines, total_words = [], 0
    for it in items:
        title = escape_md_text(it["title"])
        blurb_raw = " ".join((it["summary"] or "").split())[:350]
        blurb = escape_md_text(blurb_raw)           # escape only text
        url = it["url"]                              # DO NOT escape the URL
        bullet_lines.append(f"• *{title}* — {blurb} [Read]({url})")
        total_words += len(blurb_raw.split())

    read_mins = max(3, min(10, total_words // 160))
    footer = f"\n_{read_mins} min read • {len(items)} links • Sent 07:30 WIB_"
    message = header + "\n\n" + "\n\n".join(bullet_lines) + footer
    return message[:MAX_CHARS]

def send_telegram(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": True}

    try:
        resp = requests.post(url, json=payload, timeout=12)
        resp.raise_for_status()
        # Log Telegram API response for debugging
        print("Telegram response:", resp.json())
    except Exception as e:
        print("Failed to send Telegram message:", e)
        if hasattr(e, 'response') and e.response is not None:
            print("Telegram error response:", e.response.text)

if __name__ == "__main__":
    items = gather_items()
    msg = format_digest(items)
    send_telegram(msg)
