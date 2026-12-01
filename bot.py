# -*- coding: utf-8 -*-
"""
بوت نشر الأخبار الاحترافي - الإصدار 10.0
36 ميزة مختارة: قوالب، فلترة، إحصائيات، لوحة تحكم، إشعارات، بث متعدد، ترجمة
"""

import os
import re
import sys
import json
import time
import html as pyhtml
import hashlib
import asyncio
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta

import aiohttp
from aiohttp import web
from telethon import TelegramClient, events, utils, errors, functions, types
from telethon.sessions import StringSession
from telethon.extensions import html as tl_html

# ============================================================
# الإعدادات
# ============================================================
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()
TARGET = os.getenv("TARGET_CHANNEL", "Journalist_Gazan").strip().lstrip("@")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(x) for x in os.getenv("ADMIN_IDS", os.getenv("ADMIN_ID", "0")).split(",")
    if x.strip().isdigit()
}
GIST_ID = os.getenv("GIST_ID", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "10000"))

POLL_SECONDS = 30
POLL_MIN_AGE = 20
MAX_AGE_MIN = 180
DATA_FILE = Path("data.json")

VALID_STYLES = {"primary", "success", "danger", "link"}

logging.basicConfig(
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    level=logging.INFO,
    handlers=[logging.StreamHandler()],
)
logging.getLogger("telethon").setLevel(logging.WARNING)
log = logging.getLogger("NewsBot")


# ============================================================
# كتالوج الإيموجي البريميوم
# ============================================================
PREMIUM_EMOJI = {
    "megaphone":  ("5424818078833715060", "📣"),
    "check":      ("5206607081334906820", "✔"),
    "x":          ("5210952531676504517", "✖"),
    "bell":       ("5458603043203327669", "🔔"),
    "pin":        ("5397782960512444700", "📌"),
    "info":       ("5334544901428229844", "ℹ"),
    "gear":       ("5341715473882955310", "⚙"),
    "chart":      ("5231200819986047254", "📊"),
    "star":       ("5438496463044752972", "⭐"),
    "flame":      ("5424972470023104089", "🔥"),
    "link":       ("5271604874419647061", "🔗"),
    "lock":       ("5296369303661067030", "🔒"),
    "trash":      ("5445267414562389170", "🗑"),
    "plus":       ("5397916757333654639", "➕"),
    "pause":      ("5359543311897998264", "⏸"),
    "play":       ("5348125953090403204", "▶"),
    "loading":    ("5386367538735104399", "⏳"),
    "globe":      ("5447410659077661506", "🌐"),
    "calendar":   ("5413879192267805083", "📅"),
    "warn":       ("5447644880824181073", "⚠"),
    "question":   ("5436113877181941026", "❓"),
    "shield":     ("5251203410396458957", "🛡"),
    "diamond":    ("5427168083074628963", "💎"),
    "crown":      ("5217822164362739968", "👑"),
    "party":      ("5461151367559141950", "🎉"),
    "siren":      ("5395695537687123235", "🚨"),
    "home":       ("5416041192905265756", "🏠"),
    "envelope":   ("5253742260054409879", "✉"),
    "eyes":       ("5210956306952758910", "👀"),
    "arrow_r":    ("5416117059207572332", "➡"),
    "sun":        ("5402477260982731644", "☀"),
    "pencil":     ("5395444784611480792", "✏"),
    "back":       ("5416117059207572332", "↩"),
    "bars":       ("5231200819986047254", "📊"),
    "ban":        ("5240241223632954241", "🚫"),
    "key":        ("5296369303661067030", "🔑"),
    "font":       ("5460795800101594035", "✍"),
    "palette":    ("5461151367559141950", "🎨"),
    "sound":      ("5388632425314140043", "🔈"),
    "refresh":    ("5375338737028841420", "🔄"),
    "sparkles":   ("5325547803936572038", "✨"),
    "source":     ("5447410659077661506", "🌐"),
    "translate":  ("5447410659077661506", "🌐"),
    "image":      ("5282843764451195532", "🖼"),
}


def ce(key: str) -> str:
    item = PREMIUM_EMOJI.get(key)
    if not item or not BOT_TOKEN:
        return ""
    eid, fallback = item
    return f'<tg-emoji emoji-id="{eid}">{fallback}</tg-emoji>'


# ============================================================
# Rich API
# ============================================================
RICH_API = "https://api.telegram.org/bot{token}/{method}"
_BOT_SESSION: aiohttp.ClientSession | None = None


async def _get_session() -> aiohttp.ClientSession:
    global _BOT_SESSION
    if _BOT_SESSION is None or _BOT_SESSION.closed:
        _BOT_SESSION = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
    return _BOT_SESSION


async def rich_api(token: str, method: str, **params):
    s = await _get_session()
    url = RICH_API.format(token=token, method=method)
    async with s.post(url, json=params) as r:
        return await r.json()


async def send_rich(chat_id, html_text, reply_markup=None, media=None, **kw):
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN مطلوب")
    rm = {"html": html_text}
    if media:
        rm["media"] = media
    p = {"chat_id": chat_id, "rich_message": rm}
    if reply_markup:
        p["reply_markup"] = reply_markup
    p.update(kw)
    res = await rich_api(BOT_TOKEN, "sendRichMessage", **p)
    if not res.get("ok"):
        log.warning(f"sendRichMessage فشل: {res.get('description')}")
    return res


async def edit_rich(chat_id, message_id, html_text, reply_markup=None, media=None, **kw):
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN مطلوب")
    rm = {"html": html_text}
    if media:
        rm["media"] = media
    p = {"chat_id": chat_id, "message_id": message_id, "rich_message": rm}
    if reply_markup:
        p["reply_markup"] = reply_markup
    p.update(kw)
    res = await rich_api(BOT_TOKEN, "editMessageText", **p)
    if not res.get("ok"):
        log.warning(f"editMessageText (rich) فشل: {res.get('description')}")
    return res


# ============================================================
# الإعدادات الافتراضية الكاملة
# ============================================================
DEFAULT = {
    "sources": {},         # key -> {title, username, enabled, stats}
    "baseline": {},
    "seen": {},
    "blacklist": [],       # [{word, replacement}]
    "replacements": [],    # [{from, to}]
    "keywords_color": [],  # [{word, color}]
    "enabled": True,
    "dedup": True,
    "lang": "ar",          # ar / en
    "template": "classic", # classic / modern / colorful / minimal / detailed
    "prefix": "",
    "suffix": "",
    "time_format": "",     # مثال: "%H:%M %d/%m/%Y"
    "hide_source_links": True,
    "convert_mentions": True,
    "strip_emoji": True,
    "auto_markdown": True,
    "cross_source_dedup": True,
    "default_image": None,  # file_id أو URL
    "translate": {"enabled": False, "to": "ar"},
    "filters": {
        "lang": {"enabled": False, "allowed": ["ar", "en"]},
        "media": {"enabled": False, "mode": "with"},  # with / without
        "time": {"enabled": False, "start": "00:00", "end": "23:59"},
    },
    "notifications": {
        "on_post": False,
        "on_error": True,
        "on_blocked": True,
        "on_conn_lost": True,
    },
    "broadcast": {
        "extra_channels": [],   # قنوات إضافية
        "fallback_channel": "", # قناة احتياطية
    },
    "source_button": {
        "enabled": True,
        "text": "المصدر",
        "style": "link",
        "url": f"https://t.me/{TARGET}",
    },
    "stats": {
        "posted": 0, "skipped": 0, "errors": 0,
        "per_source": {},  # key -> {posted, skipped, errors}
        "history": [],     # [{ts, source, preview}]
        "since": datetime.now().isoformat(),
    },
}
DATA: dict = {}
DIRTY = False
LOCK = None
client: TelegramClient = None
bot: TelegramClient = None
TARGET_ENT = None
PREMIUM = False
RECENT_HASHES: dict = {}
PENDING: dict = {}


def mark_dirty():
    global DIRTY
    DIRTY = True


def deep_merge(dst: dict, src: dict):
    for k, v in src.items():
        if k in dst and isinstance(dst[k], dict) and isinstance(v, dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = v


def load_local():
    d = json.loads(json.dumps(DEFAULT))
    if DATA_FILE.exists():
        try:
            deep_merge(d, json.loads(DATA_FILE.read_text(encoding="utf-8")))
        except Exception as e:
            log.error(f"قراءة data.json فشلت: {e}")
    # تطبيع blacklist القديمة
    new_bl = []
    for item in d.get("blacklist", []):
        if isinstance(item, str):
            new_bl.append({"word": item, "replacement": ""})
        elif isinstance(item, dict) and "word" in item:
            new_bl.append({"word": item["word"],
                           "replacement": item.get("replacement", "")})
    d["blacklist"] = new_bl
    # تطبيع sources
    for k, v in list(d.get("sources", {}).items()):
        if "enabled" not in v:
            v["enabled"] = True
    return d


async def gist_load():
    if not (GIST_ID and GITHUB_TOKEN):
        return None
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                f"https://api.github.com/gists/{GIST_ID}",
                headers={"Authorization": f"token {GITHUB_TOKEN}"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as r:
                if r.status == 200:
                    g = await r.json()
                    f = g.get("files", {}).get("data.json")
                    if f:
                        return json.loads(f["content"])
    except Exception as e:
        log.error(f"Gist load: {e}")
    return None


async def gist_save(d):
    if not (GIST_ID and GITHUB_TOKEN):
        return
    try:
        async with aiohttp.ClientSession() as s:
            async with s.patch(
                f"https://api.github.com/gists/{GIST_ID}",
                headers={"Authorization": f"token {GITHUB_TOKEN}",
                         "Accept": "application/vnd.github.v3+json"},
                json={"files": {"data.json": {"content": json.dumps(d, ensure_ascii=False)}}},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as r:
                if r.status != 200:
                    log.error(f"Gist save status {r.status}")
    except Exception as e:
        log.error(f"Gist save: {e}")


async def saver_loop():
    global DIRTY
    while True:
        await asyncio.sleep(10)
        if DIRTY:
            DIRTY = False
            try:
                DATA_FILE.write_text(json.dumps(DATA, ensure_ascii=False), encoding="utf-8")
            except Exception as e:
                log.error(f"حفظ محلي: {e}")
            await gist_save(DATA)


# ============================================================
# تنظيف النص
# ============================================================
TG_HREF = re.compile(r"(?:t\.me|telegram\.me|telegram\.dog|^tg://)", re.I)
ANCHOR = re.compile(r'<a\s+href="([^"]*)"[^>]*>(.*?)</a>', re.S | re.I)
URL = re.compile(r'(?:https?://|tg://|www\.|(?:t|telegram)\.me/)[^\s<>"]+', re.I)
MENTION = re.compile(r"(?<![\w/@.])@[A-Za-z][A-Za-z0-9_]{3,31}")
PROMO = re.compile(
    r"(اشترك|إشترك|اشتراك|تابعنا|تابعونا|انضم|انضموا|للانضمام|قناتنا|رابط|للمزيد|"
    r"المصدر|مصدر|للتواصل|للاعلان|للإعلان|join|subscribe|follow|source|via)",
    re.I,
)
MARK = "\x00"

KNOWN_TAGS = re.compile(
    r"</?(b|strong|i|em|u|ins|s|strike|del|code|pre|a|mark|sub|sup|blockquote|"
    r"h[1-6]|p|ul|ol|li|details|summary|table|tr|td|th|caption|figure|figcaption|"
    r"img|video|audio|hr|aside|footer|cite|tg-spoiler|tg-emoji|tg-time|tg-math|"
    r"tg-collage|tg-slideshow|tg-map|tg-thinking)\b",
    re.I,
)

TAG_ALIAS = [
    (re.compile(r"<strong\b([^>]*)>", re.I), r"<b\1>"),
    (re.compile(r"</strong>", re.I), "</b>"),
    (re.compile(r"<em\b([^>]*)>", re.I), r"<i\1>"),
    (re.compile(r"</em>", re.I), "</i>"),
    (re.compile(r"<ins\b([^>]*)>", re.I), r"<u\1>"),
    (re.compile(r"</ins>", re.I), "</u>"),
    (re.compile(r"<strike\b([^>]*)>", re.I), r"<s\1>"),
    (re.compile(r"</strike>", re.I), "</s>"),
    (re.compile(r"<del\b([^>]*)>", re.I), r"<s\1>"),
    (re.compile(r"</del>", re.I), "</s>"),
]

EMOJI_RE = re.compile(
    "["
    "\U0001F000-\U0001FAFF"
    "\u2600-\u27BF"
    "\u2B00-\u2BFF"
    "\u2300-\u23FF"
    "\u2190-\u21FF"
    "\u2900-\u297F"
    "\u00A9\u00AE\u203C\u2049\u2122\u2139\u3030\u303D\u3297\u3299"
    "\uFE0F\u200D"
    "\u20E3"
    "\U0001F1E6-\U0001F1FF"
    "\U000E0020-\U000E007F"
    "]+",
    flags=re.UNICODE,
)


def strip_emoji(text: str) -> str:
    if not text:
        return text
    cleaned = EMOJI_RE.sub("", text)
    cleaned = cleaned.replace("\ufe0f", "").replace("\u200d", "")
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


MENTION_RE_STRIP = re.compile(r"(?<![\w/@.])@[A-Za-z][A-Za-z0-9_]{3,31}")


def remove_mentions(text: str) -> str:
    if not text:
        return text
    out = MENTION_RE_STRIP.sub("", text)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def convert_mentions_to_links(text: str) -> str:
    """تحويل @user إلى رابط tg://resolve."""
    if not text:
        return text
    def rep(m):
        u = m.group(0)
        name = u.lstrip("@")
        return f'<a href="https://t.me/{name}">{u}</a>'
    return re.sub(r"(?<![\w/@.])@([A-Za-z][A-Za-z0-9_]{3,31})", rep, text)


def normalize_tags(h: str) -> str:
    for pat, repl in TAG_ALIAS:
        h = pat.sub(repl, h)
    return h


def clean_html(h: str) -> str:
    h = normalize_tags(h)

    def anchor_sub(m):
        href, inner = m.group(1), m.group(2)
        return MARK if TG_HREF.search(href) else inner

    h = ANCHOR.sub(anchor_sub, h)
    h = URL.sub(MARK, h)

    out = []
    for line in h.split("\n"):
        if MARK in line:
            stripped = line.replace(MARK, "")
            visible = re.sub(r"<[^>]+>", "", stripped)
            letters = re.sub(r"[\W_]+", "", visible)
            if PROMO.search(visible) or len(letters) < 3:
                continue
            stripped = re.sub(r"(?:[\s|\-–—:•·]|&nbsp;)+((?:</[^>]+>)*)$", r"\1", stripped)
            line = stripped.strip()
        out.append(line.rstrip())
    res = "\n".join(out)
    res = re.sub(r"\n{3,}", "\n\n", res).strip()
    return res


def norm_hash(plain: str):
    t = re.sub(r"[\W_]+", "", plain)[:250]
    if len(t) < 15:
        return None
    return hashlib.md5(t.encode("utf-8")).hexdigest()


def detect_lang(text: str) -> str:
    arabic = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if arabic > latin:
        return "ar"
    if latin > arabic:
        return "en"
    return "ar"


# ============================================================
# تطبيق الإعدادات على النص
# ============================================================
def apply_replacements(text: str) -> str:
    for item in DATA.get("replacements", []):
        frm = item.get("from")
        to = item.get("to", "")
        if frm:
            text = re.sub(re.escape(frm), to, text, flags=re.I)
    return text


def apply_keyword_colors(text: str) -> str:
    for item in DATA.get("keywords_color", []):
        w = item.get("word")
        color = item.get("color", "#FFFF00")
        if not w:
            continue
        pattern = re.compile(rf"\b{re.escape(w)}\b", re.I)
        def rep(m):
            return f'<mark style="background:{color}">{m.group(0)}</mark>'
        text = pattern.sub(rep, text)
    return text


def apply_time_format(text: str, dt: datetime) -> str:
    fmt = DATA.get("time_format") or ""
    if not fmt:
        return text
    try:
        ts = dt.astimezone(timezone.utc).strftime(fmt)
    except Exception:
        return text
    return f"{text}\n\n<tg-time unix=\"{int(dt.timestamp())}\">{ts}</tg-time>"


def apply_prefix_suffix(text: str) -> str:
    pre = DATA.get("prefix") or ""
    suf = DATA.get("suffix") or ""
    if pre:
        text = f"{pre}\n{text}"
    if suf:
        text = f"{text}\n{suf}"
    return text


# ============================================================
# القوالب
# ============================================================
TEMPLATES = {
    "classic": {
        "title_tag": "h2",
        "wrap": lambda body: f"<div>{body}</div>",
        "desc": "كلاسيكي: عنوان بارز + نص عادي",
    },
    "modern": {
        "title_tag": "h3",
        "wrap": lambda body: f"<blockquote>{body}</blockquote>",
        "desc": "حديث: نص داخل اقتباس",
    },
    "colorful": {
        "title_tag": "h2",
        "wrap": lambda body: f"<p><mark>{body}</mark></p>",
        "desc": "ملون: خلفية صفراء للنص",
    },
    "minimal": {
        "title_tag": "p",
        "wrap": lambda body: body,
        "desc": "مصغر: بلا تنسيق إضافي",
    },
    "detailed": {
        "title_tag": "h2",
        "wrap": lambda body: f"<details open><summary>الخبر</summary>{body}</details>",
        "desc": "مفصّل: قابل للطي",
    },
}


def apply_template(body_html: str) -> str:
    tpl = TEMPLATES.get(DATA.get("template", "classic"), TEMPLATES["classic"])
    return tpl["wrap"](body_html)


# ============================================================
# الترجمة (Google Translate المجاني)
# ============================================================
async def translate_text(text: str, to: str = "ar") -> str:
    if not text:
        return text
    try:
        async with aiohttp.ClientSession() as s:
            url = "https://translate.googleapis.com/translate_a/single"
            params = {"client": "gtx", "sl": "auto", "tl": to, "dt": "t", "q": text}
            async with s.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 200:
                    data = await r.json()
                    return "".join(seg[0] for seg in data[0] if seg[0])
    except Exception as e:
        log.warning(f"ترجمة: {e}")
    return text


# ============================================================
# تحويل نص → Rich HTML
# ============================================================
def to_rich_html(raw: str) -> str:
    if not raw:
        return ""
    body = raw
    if not KNOWN_TAGS.search(body):
        body = pyhtml.escape(body)
    else:
        body = normalize_tags(body)

    saved = []
    def _save(m):
        saved.append(m.group(0))
        return f"\x01{len(saved)-1}\x01"
    body = re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji>", _save, body, flags=re.S | re.I)
    body = strip_emoji(body)
    def _restore(m):
        return saved[int(m.group(1))]
    body = re.sub(r"\x01(\d+)\x01", _restore, body)

    lines = [ln.rstrip() for ln in body.split("\n")]
    blocks: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i].strip()
        if not ln:
            i += 1
            continue
        bare = re.sub(r"<[^>]+>", "", ln)
        if len(bare) <= 90 and not re.search(r"[.!؟?]$", bare) and i + 1 < n and lines[i + 1].strip():
            blocks.append(f"<h2>{ln}</h2>")
            i += 1
            continue
        if re.match(r"^[\-\•\*]\s+", ln):
            items = []
            while i < n and re.match(r"^[\-\•\*]\s+", lines[i].strip()):
                items.append(f'<li><p>{re.sub(r"^[\-\•\*]\s+", "", lines[i].strip())}</p></li>')
                i += 1
            blocks.append("<ul>" + "".join(items) + "</ul>")
            continue
        if re.match(r"^\d+[\.\)]\s+", ln):
            items = []
            while i < n and re.match(r"^\d+[\.\)]\s+", lines[i].strip()):
                items.append(f'<li><p>{re.sub(r"^\d+[\.\)]\s+", "", lines[i].strip())}</p></li>')
                i += 1
            blocks.append("<ol>" + "".join(items) + "</ol>")
            continue
        para = [ln]
        i += 1
        while i < n and lines[i].strip() and not re.match(r"^[\-\•\*]\s+|^\d+[\.\)]\s+", lines[i]):
            para.append(lines[i].strip())
            i += 1
        blocks.append("<p>" + " ".join(para) + "</p>")
    return "".join(blocks) if blocks else f"<p>{body}</p>"


# ============================================================
# فلترة
# ============================================================
def match_blacklist(raw_text: str) -> dict | None:
    if not raw_text:
        return None
    low = raw_text.lower()
    for item in DATA.get("blacklist", []):
        word = (item.get("word") or "").lower()
        if word and word in low:
            return item
    return None


def passes_time_filter() -> bool:
    f = DATA["filters"]["time"]
    if not f.get("enabled"):
        return True
    try:
        now = datetime.now(timezone.utc).strftime("%H:%M")
        return f["start"] <= now <= f["end"]
    except Exception:
        return True


def passes_lang_filter(text: str) -> bool:
    f = DATA["filters"]["lang"]
    if not f.get("enabled"):
        return True
    lang = detect_lang(text)
    return lang in f.get("allowed", ["ar", "en"])


def passes_media_filter(has_media: bool) -> bool:
    f = DATA["filters"]["media"]
    if not f.get("enabled"):
        return True
    if f.get("mode") == "with":
        return has_media
    if f.get("mode") == "without":
        return not has_media
    return True


def build_source_button() -> dict | None:
    cfg = DATA.get("source_button", {})
    if not cfg.get("enabled", True):
        return None
    text = strip_emoji(cfg.get("text") or "المصدر")
    if not text:
        text = "المصدر"
    style = cfg.get("style", "link")
    if style not in VALID_STYLES:
        style = "link"
    url = cfg.get("url") or f"https://t.me/{TARGET}"
    return {"inline_keyboard": [[
        {"text": text, "style": style, "url": url}
    ]]}


# ============================================================
# الإشعارات
# ============================================================
async def notify(kind: str, text: str):
    cfg = DATA.get("notifications", {})
    key = f"on_{kind}"
    if not cfg.get(key):
        return
    if not bot or not ADMIN_IDS:
        return
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(admin, text, parse_mode="html")
        except Exception:
            pass


# ============================================================
# الإرسال
# ============================================================
async def safe(fn, tries=4):
    for _ in range(tries):
        try:
            return await fn()
        except errors.FloodWaitError as e:
            log.warning(f"FloodWait {e.seconds}s")
            await asyncio.sleep(e.seconds + 1)
        except (ConnectionError, asyncio.TimeoutError) as e:
            log.warning(f"اتصال: {e}")
            await asyncio.sleep(3)
        except errors.RPCError as e:
            log.error(f"RPC: {e}")
            return None
    return await fn()


async def _tg_send(target_ent, html_text: str, reply_markup=None):
    return await safe(lambda: client.send_message(
        target_ent, html_text[:4096], parse_mode="html",
        link_preview=False, buttons=reply_markup))


async def _tg_send_media(target_ent, msgs, caption_html: str, reply_markup=None):
    files = msgs if len(msgs) > 1 else msgs[0]
    caps = ([caption_html] + [""] * (len(msgs) - 1)) if len(msgs) > 1 else caption_html
    try:
        await safe(lambda: client.send_file(
            target_ent, files, caption=caps, parse_mode="html",
            buttons=reply_markup))
    except Exception as e:
        log.warning(f"إرسال وسائط فشل ({e})")
        temp_files = []
        try:
            for m in msgs:
                if m.file and m.file.size and m.file.size > 45 * 1024 * 1024:
                    log.warning("تخطي ملف > 45MB")
                    continue
                path = await client.download_media(m, file="/tmp/")
                if path:
                    temp_files.append(path)
            if not temp_files:
                if caption_html:
                    await _tg_send(target_ent, caption_html, reply_markup)
                return
            single = len(temp_files) == 1
            await safe(lambda: client.send_file(
                target_ent,
                temp_files if not single else temp_files[0],
                caption=caps if not single else caption_html,
                parse_mode="html",
                buttons=reply_markup,
            ))
        finally:
            for p in temp_files:
                if os.path.exists(p):
                    os.remove(p)


async def send_to_channel(target_ent, html_text: str, msgs=None, reply_markup=None):
    rich = to_rich_html(html_text)
    if BOT_TOKEN:
        try:
            if msgs:
                media_items = []
                html_media_blocks = []
                for idx, m in enumerate(msgs):
                    mid = f"m{idx}"
                    try:
                        if getattr(m, "photo", None):
                            media_items.append({"id": mid, "media": {"type": "photo", "media": str(m.photo.id)}})
                            html_media_blocks.append(f'<figure><img src="tg://photo?id={mid}"/></figure>')
                        elif getattr(m, "video", None):
                            media_items.append({"id": mid, "media": {"type": "video", "media": str(m.video.id)}})
                            html_media_blocks.append(f'<figure><video src="tg://video?id={mid}"/></figure>')
                    except Exception:
                        continue
                if media_items:
                    cap = rich
                    rich_html = "".join(html_media_blocks) + (f"<p>{cap}</p>" if cap else "")
                    res = await send_rich(target_ent, rich_html, media=media_items, reply_markup=reply_markup)
                    if res.get("ok"):
                        return res
            else:
                res = await send_rich(target_ent, rich, reply_markup=reply_markup)
                if res.get("ok"):
                    return res
        except Exception as e:
            log.warning(f"Rich: {e}")
    # fallback
    if msgs:
        return await _tg_send_media(target_ent, msgs, html_text, reply_markup)
    return await _tg_send(target_ent, html_text, reply_markup)


# ============================================================
# النشر
# ============================================================
async def publish(source_key, msgs):
    if not passes_time_filter():
        DATA["stats"]["skipped"] += 1
        return

    text_msg = next((m for m in msgs if m.raw_text), None)
    raw = text_msg.raw_text if text_msg else ""

    hit = match_blacklist(raw)
    if hit:
        DATA["stats"]["skipped"] += 1
        src_title = DATA["sources"].get(source_key, {}).get("title", source_key)
        await notify("blocked",
                     f"<p>⛔ خبر محظور من: <b>{pyhtml.escape(src_title)}</b></p>"
                     f"<p>بسبب: <code>{pyhtml.escape(hit['word'])}</code></p>")
        repl = hit.get("replacement") or ""
        if repl.strip():
            await send_to_channel(TARGET_ENT, repl, reply_markup=build_source_button())
        return

    if not passes_lang_filter(raw):
        DATA["stats"]["skipped"] += 1
        return

    media_msgs = [
        m for m in msgs
        if m.media and not isinstance(m.media, (types.MessageMediaWebPage,
                                                types.MessageMediaPoll,
                                                types.MessageMediaUnsupported))
    ]
    if not passes_media_filter(bool(media_msgs)):
        DATA["stats"]["skipped"] += 1
        return

    html_text = ""
    if text_msg:
        h = tl_html.unparse(text_msg.raw_text, text_msg.entities or [])
        h = normalize_tags(h)
        html_text = clean_html(h)
        if DATA.get("strip_emoji", True):
            html_text = strip_emoji(html_text)
        if DATA.get("convert_mentions", True):
            html_text = convert_mentions_to_links(html_text)
        else:
            html_text = remove_mentions(html_text)
        html_text = apply_replacements(html_text)
        html_text = apply_keyword_colors(html_text)
        if DATA["translate"].get("enabled"):
            html_text = await translate_text(html_text, DATA["translate"].get("to", "ar"))
        if text_msg.date:
            html_text = apply_time_format(html_text, text_msg.date)
        html_text = apply_prefix_suffix(html_text)
        html_text = apply_template(html_text)

    if not html_text and not media_msgs:
        return

    plain = tl_html.parse(html_text)[0] if html_text else ""

    if DATA["dedup"] and plain:
        hh = norm_hash(plain)
        if hh:
            now = time.time()
            for k in [k for k, t in RECENT_HASHES.items() if now - t > 7200]:
                RECENT_HASHES.pop(k, None)
            if hh in RECENT_HASHES:
                DATA["stats"]["skipped"] += 1
                return
            RECENT_HASHES[hh] = now

    # بناء قائمة القنوات (رئيسية + إضافية + احتياطية)
    targets = [TARGET_ENT]
    for ch in DATA["broadcast"].get("extra_channels", []):
        try:
            targets.append(await client.get_entity(ch))
        except Exception:
            pass

    kb = build_source_button()
    for i, tgt in enumerate(targets):
        try:
            await send_to_channel(tgt, html_text, media_msgs or None, reply_markup=kb)
        except Exception as e:
            DATA["stats"]["errors"] += 1
            log.warning(f"نشر إلى {tgt}: {e}")
            if i == 0 and DATA["broadcast"].get("fallback_channel"):
                try:
                    fb = await client.get_entity(DATA["broadcast"]["fallback_channel"])
                    await send_to_channel(fb, html_text, media_msgs or None, reply_markup=kb)
                except Exception:
                    pass

    DATA["stats"]["posted"] += 1
    ps = DATA["stats"]["per_source"].setdefault(source_key, {"posted": 0, "skipped": 0, "errors": 0})
    ps["posted"] += 1
    src_title = DATA["sources"].get(source_key, {}).get("title", source_key)
    DATA["stats"]["history"].append({
        "ts": datetime.now().isoformat(),
        "source": src_title,
        "preview": plain[:80],
    })
    if len(DATA["stats"]["history"]) > 100:
        DATA["stats"]["history"] = DATA["stats"]["history"][-100:]
    mark_dirty()
    await notify("post", f"<p>✅ نُشر من: <b>{pyhtml.escape(src_title)}</b></p>")


async def handle_group(chat_id, msgs):
    key = str(chat_id)
    if not DATA["enabled"] or key not in DATA["sources"]:
        return
    if not DATA["sources"][key].get("enabled", True):
        return
    msgs = sorted([m for m in msgs if not m.action], key=lambda m: m.id)
    if not msgs:
        return
    async with LOCK:
        seen = DATA["seen"].setdefault(key, [])
        new = [m for m in msgs if m.id not in seen]
        if not new:
            return
        for m in new:
            seen.append(m.id)
        if len(seen) > 200:
            del seen[: len(seen) - 200]
        mark_dirty()
        try:
            await publish(key, new)
        except Exception as e:
            DATA["stats"]["errors"] += 1
            log.error(f"فشل النشر: {e}", exc_info=True)
            await notify("error", f"<p>❌ فشل نشر من <code>{pyhtml.escape(key)}</code>: {pyhtml.escape(str(e)[:100])}</p>")


# ============================================================
# المراقبة
# ============================================================
async def on_new(ev):
    m = ev.message
    if ev.is_private or m.grouped_id:
        return
    if str(ev.chat_id) in DATA["sources"]:
        await handle_group(ev.chat_id, [m])


async def on_album(ev):
    if str(ev.chat_id) in DATA["sources"]:
        await handle_group(ev.chat_id, list(ev.messages))


async def poller():
    last_conn = True
    while True:
        await asyncio.sleep(POLL_SECONDS)
        try:
            if not client.is_connected():
                if last_conn:
                    await notify("conn_lost", "<p>⚠️ انقطع الاتصال بـ Telegram — إعادة محاولة...</p>")
                    last_conn = False
                await client.connect()
            else:
                if not last_conn:
                    last_conn = True
            now = datetime.now(timezone.utc)
            for key in list(DATA["sources"]):
                if not DATA["sources"][key].get("enabled", True):
                    continue
                try:
                    msgs = await client.get_messages(int(key), limit=30)
                except Exception as e:
                    log.warning(f"poll {key}: {e}")
                    continue
                base = DATA["baseline"].get(key, 0)
                fresh = [
                    m for m in msgs
                    if m.id > base
                    and (now - m.date) < timedelta(minutes=MAX_AGE_MIN)
                    and (now - m.date) > timedelta(seconds=POLL_MIN_AGE)
                ]
                groups = {}
                for m in fresh:
                    groups.setdefault(m.grouped_id or f"s{m.id}", []).append(m)
                for g in sorted(groups.values(), key=lambda g: g[0].id):
                    await handle_group(int(key), g)
                await asyncio.sleep(0.3)
        except Exception as e:
            log.error(f"poller: {e}")


# ============================================================
# إدارة المصادر
# ============================================================
async def resolve_and_join(token: str):
    token = token.strip().strip(",;")
    m = re.match(r"(?:https?://)?(?:t|telegram)\.me/(?:joinchat/|\+)([\w-]+)", token)
    if m:
        h = m.group(1)
        chk = await client(functions.messages.CheckChatInviteRequest(h))
        if isinstance(chk, types.ChatInviteAlready):
            return chk.chat
        upd = await client(functions.messages.ImportChatInviteRequest(h))
        return upd.chats[0]
    name = re.sub(r"^(?:https?://)?(?:t|telegram)\.me/", "", token).lstrip("@")
    name = name.split("/")[0].split("?")[0]
    ent = await client.get_entity(name)
    if isinstance(ent, types.Channel):
        try:
            await client(functions.channels.JoinChannelRequest(ent))
        except errors.UserAlreadyParticipantError:
            pass
        except Exception as e:
            log.warning(f"انضمام: {e}")
    return ent


async def add_source(ent) -> str:
    if not isinstance(ent, (types.Channel, types.Chat)):
        return "❌ هذا ليس قناة/مجموعة"
    pid = utils.get_peer_id(ent)
    key = str(pid)
    title = getattr(ent, "title", str(pid))
    if getattr(ent, "username", None) and ent.username.lower() == TARGET.lower():
        return "⛔ لا يمكن إضافة قناتك الخاصة كمصدر"
    if key in DATA["sources"]:
        return f"⚠️ موجودة مسبقاً: {pyhtml.escape(title)}"
    last = await client.get_messages(ent, limit=1)
    DATA["baseline"][key] = last[0].id if last else 0
    DATA["sources"][key] = {"title": title, "username": getattr(ent, "username", None),
                            "enabled": True}
    mark_dirty()
    return f"✅ أُضيفت: <b>{pyhtml.escape(title)}</b>"


# ============================================================
# ReplyKeyboard — الأزرار الديناميكية
# ============================================================
def kb_menu() -> dict:
    return {
        "keyboard": [
            [{"text": "📊 الحالة"}, {"text": "📡 المصادر"}],
            [{"text": "⏸ إيقاف"} if DATA.get("enabled") else {"text": "▶ تشغيل"}],
            [{"text": "🎨 القوالب"}, {"text": "🔤 المحتوى"}],
            [{"text": "🔍 الفلاتر"}, {"text": "🔔 الإشعارات"}],
            [{"text": "📜 السجل"}, {"text": "⚙ إعدادات"}],
            [{"text": "🌐 اللغة"}, {"text": "❓ مساعدة"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
        "input_field_placeholder": "اختر من الأزرار",
    }


def kb_sources() -> dict:
    rows = [[{"text": "➕ إضافة مصدر"}, {"text": "➖ حذف مصدر"}]]
    if DATA["sources"]:
        for i, (k, v) in enumerate(DATA["sources"].items(), 1):
            mark = "✅" if v.get("enabled", True) else "⏸"
            rows.append([{"text": f"{mark} {i}. {v['title'][:30]}"}])
    rows.append([{"text": "🔙 رجوع"}])
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}


def kb_content() -> dict:
    rows = [
        [{"text": "➕ إضافة كلمة محظورة"}],
        [{"text": "🔁 إضافة استبدال"}],
        [{"text": "🎨 كلمة ملونة"}],
        [{"text": "📋 عرض كل المحتوى"}],
        [{"text": "🔙 رجوع"}],
    ]
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}


def kb_filters() -> dict:
    f_lang = DATA["filters"]["lang"]["enabled"]
    f_media = DATA["filters"]["media"]["enabled"]
    f_time = DATA["filters"]["time"]["enabled"]
    return {
        "keyboard": [
            [{"text": f"{'⏸' if f_lang else '▶'} فلترة اللغة"}],
            [{"text": f"{'⏸' if f_media else '▶'} فلترة الوسائط"}],
            [{"text": f"{'⏸' if f_time else '▶'} فلترة الوقت"}],
            [{"text": f"{'⏸' if DATA['dedup'] else '▶'} منع التكرار"}],
            [{"text": "🔙 رجوع"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def kb_notifications() -> dict:
    n = DATA.get("notifications", {})
    return {
        "keyboard": [
            [{"text": f"{'⏸' if n.get('on_post') else '▶'} عند النشر"}],
            [{"text": f"{'⏸' if n.get('on_error') else '▶'} عند خطأ"}],
            [{"text": f"{'⏸' if n.get('on_blocked') else '▶'} عند كلمة محظورة"}],
            [{"text": f"{'⏸' if n.get('on_conn_lost') else '▶'} عند انقطاع الاتصال"}],
            [{"text": "🔙 رجوع"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def kb_templates() -> dict:
    cur = DATA.get("template", "classic")
    rows = []
    for key in TEMPLATES:
        mark = "✅" if cur == key else "  "
        rows.append([{"text": f"{mark} {key}"}])
    rows.append([{"text": "🔙 رجوع"}])
    return {"keyboard": rows, "resize_keyboard": True, "is_persistent": True}


def kb_settings() -> dict:
    return {
        "keyboard": [
            [{"text": "✏ البادئة"}, {"text": "✏ اللاحقة"}],
            [{"text": "⏰ تنسيق الوقت"}],
            [{"text": "🔗 زر المصدر"}],
            [{"text": "🖼 صورة افتراضية"}],
            [{"text": "🌐 الترجمة"}],
            [{"text": "📢 قنوات البث"}],
            [{"text": "🔙 رجوع"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


# ============================================================
# العرض
# ============================================================
async def _reply(ev_or_chat, html_text, reply_markup):
    chat_id = getattr(ev_or_chat, "chat_id", ev_or_chat)
    rich = to_rich_html(html_text)
    if BOT_TOKEN:
        try:
            res = await send_rich(chat_id, rich, reply_markup=reply_markup)
            if res.get("ok"):
                return
        except Exception:
            pass
    try:
        await bot.send_message(chat_id, strip_emoji(html_text), parse_mode="html",
                               buttons=reply_markup)
    except Exception:
        pass


async def show_main(ev_or_chat):
    s = DATA.get("stats", {})
    txt = (
        f"<h2>🏠 لوحة التحكم</h2>"
        "<table>"
        f"<tr><td>الحالة</td><td>{'مفعّل' if DATA.get('enabled') else 'متوقف'}</td></tr>"
        f"<tr><td>المصادر</td><td>{len(DATA.get('sources', {}))}</td></tr>"
        f"<tr><td>منشور</td><td>{s.get('posted', 0)}</td></tr>"
        f"<tr><td>متخطى</td><td>{s.get('skipped', 0)}</td></tr>"
        f"<tr><td>أخطاء</td><td>{s.get('errors', 0)}</td></tr>"
        f"<tr><td>القالب</td><td>{DATA.get('template')}</td></tr>"
        f"<tr><td>اللغة</td><td>{DATA.get('lang')}</td></tr>"
        "</table>"
    )
    await _reply(ev_or_chat, txt, kb_menu())


# ============================================================
# معالج الأزرار
# ============================================================
async def button_handler(ev):
    text = (ev.raw_text or "").strip()
    if not text:
        return
    if ev.sender_id not in ADMIN_IDS:
        return

    st = PENDING.get(ev.sender_id)
    if st:
        if text in ("🔙 رجوع", "إلغاء"):
            PENDING.pop(ev.sender_id, None)
            return await show_main(ev)
        return await _handle_pending(ev, st, text)

    # ======== القائمة الرئيسية ========
    if text == "📊 الحالة":
        return await show_main(ev)
    if text == "📡 المصادر":
        return await _reply(ev, "<h2>📡 المصادر</h2><p>اختر الإجراء</p>", kb_sources())
    if text in ("⏸ إيقاف", "▶ تشغيل"):
        DATA["enabled"] = not DATA.get("enabled", True)
        mark_dirty()
        return await show_main(ev)
    if text == "🎨 القوالب":
        lines = "\n".join(f"<li><p><b>{k}</b>: {v['desc']}</p></li>" for k, v in TEMPLATES.items())
        return await _reply(ev, f"<h2>🎨 القوالب</h2><ul>{lines}</ul>", kb_templates())
    if text == "🔤 المحتوى":
        return await _reply(ev, "<h2>🔤 إدارة المحتوى</h2>", kb_content())
    if text == "🔍 الفلاتر":
        return await _reply(ev, "<h2>🔍 الفلاتر</h2>", kb_filters())
    if text == "🔔 الإشعارات":
        return await _reply(ev, "<h2>🔔 الإشعارات</h2>", kb_notifications())
    if text == "📜 السجل":
        h = DATA["stats"].get("history", [])
        if not h:
            return await _reply(ev, "<p>لا يوجد سجل بعد.</p>", kb_menu())
        rows = "".join(
            f"<tr><td>{i}</td><td>{pyhtml.escape(it['source'])}</td>"
            f"<td>{pyhtml.escape(it['preview'])}</td></tr>"
            for i, it in enumerate(reversed(h[-30:]), 1)
        )
        return await _reply(ev,
            "<h2>📜 آخر النشرات</h2>"
            "<table><tr><th>#</th><th>المصدر</th><th>المقتطف</th></tr>"
            + rows + "</table>", kb_menu())
    if text == "⚙ إعدادات":
        return await _reply(ev, "<h2>⚙ إعدادات متقدمة</h2>", kb_settings())
    if text == "🌐 اللغة":
        DATA["lang"] = "en" if DATA.get("lang") == "ar" else "ar"
        mark_dirty()
        return await show_main(ev)
    if text == "❓ مساعدة":
        return await _reply(ev, (
            "<h2>❓ المساعدة</h2>"
            "<p>كل الأوامر أصبحت أزراراً. اختر من القوائم.</p>"
        ), kb_menu())

    # ======== القوالب ========
    if text.strip("✅ ").strip() in TEMPLATES:
        key = text.strip("✅ ").strip()
        DATA["template"] = key
        mark_dirty()
        return await _reply(ev, f"<p>تم اختيار القالب: <b>{key}</b></p>", kb_templates())

    # ======== المصادر ========
    if text == "➕ إضافة مصدر":
        PENDING[ev.sender_id] = {"action": "add_source"}
        return await _reply(ev, "<p>أرسل يوزر القناة أو رابطها.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "➖ حذف مصدر":
        PENDING[ev.sender_id] = {"action": "del_source"}
        return await _reply(ev, "<p>أرسل رقم المصدر أو يوزره.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text.startswith(("✅ ", "⏸ ")) and ". " in text:
        idx = text.split(". ", 1)[0].lstrip("✅⏸ ")
        if idx.isdigit():
            keys = list(DATA["sources"])
            i = int(idx) - 1
            if 0 <= i < len(keys):
                k = keys[i]
                DATA["sources"][k]["enabled"] = not DATA["sources"][k].get("enabled", True)
                mark_dirty()
                return await _reply(ev, f"<p>{'✅ مفعّل' if DATA['sources'][k]['enabled'] else '⏸ متوقف'}: {pyhtml.escape(DATA['sources'][k]['title'])}</p>", kb_sources())

    # ======== المحتوى ========
    if text == "➕ إضافة كلمة محظورة":
        PENDING[ev.sender_id] = {"action": "bl_word"}
        return await _reply(ev, "<p>أرسل الكلمة.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🔁 إضافة استبدال":
        PENDING[ev.sender_id] = {"action": "rep_from"}
        return await _reply(ev, "<p>أرسل الكلمة الأصلية.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🎨 كلمة ملونة":
        PENDING[ev.sender_id] = {"action": "color_word"}
        return await _reply(ev, "<p>أرسل الكلمة المراد تلوينها.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "📋 عرض كل المحتوى":
        bl = "".join(f"<tr><td>{i}</td><td>{pyhtml.escape(it['word'])}</td><td>{pyhtml.escape(it.get('replacement','—'))}</td></tr>" for i, it in enumerate(DATA['blacklist'], 1))
        rep = "".join(f"<tr><td>{pyhtml.escape(it['from'])}</td><td>{pyhtml.escape(it['to'])}</td></tr>" for it in DATA.get('replacements', []))
        col = "".join(f"<tr><td>{pyhtml.escape(it['word'])}</td><td>{pyhtml.escape(it['color'])}</td></tr>" for it in DATA.get('keywords_color', []))
        return await _reply(ev, (
            "<h2>📋 المحتوى</h2>"
            "<h3>كلمات محظورة</h3><table><tr><th>#</th><th>كلمة</th><th>بديل</th></tr>" + bl + "</table>"
            "<h3>استبدالات</h3><table><tr><th>من</th><th>إلى</th></tr>" + rep + "</table>"
            "<h3>كلمات ملونة</h3><table><tr><th>كلمة</th><th>لون</th></tr>" + col + "</table>"
        ), kb_content())

    # ======== الفلاتر ========
    if "فلترة اللغة" in text:
        DATA["filters"]["lang"]["enabled"] = not DATA["filters"]["lang"]["enabled"]
        mark_dirty()
        return await _reply(ev, "<p>تم التبديل</p>", kb_filters())
    if "فلترة الوسائط" in text:
        DATA["filters"]["media"]["enabled"] = not DATA["filters"]["media"]["enabled"]
        mark_dirty()
        return await _reply(ev, "<p>تم التبديل</p>", kb_filters())
    if "فلترة الوقت" in text:
        DATA["filters"]["time"]["enabled"] = not DATA["filters"]["time"]["enabled"]
        mark_dirty()
        return await _reply(ev, "<p>تم التبديل</p>", kb_filters())
    if "منع التكرار" in text:
        DATA["dedup"] = not DATA["dedup"]
        mark_dirty()
        return await _reply(ev, "<p>تم التبديل</p>", kb_filters())

    # ======== الإشعارات ========
    for key, label in [
        ("on_post", "عند النشر"),
        ("on_error", "عند خطأ"),
        ("on_blocked", "عند كلمة محظورة"),
        ("on_conn_lost", "عند انقطاع الاتصال"),
    ]:
        if label in text:
            DATA["notifications"][key] = not DATA["notifications"].get(key)
            mark_dirty()
            return await _reply(ev, "<p>تم التبديل</p>", kb_notifications())

    # ======== الإعدادات ========
    if text == "✏ البادئة":
        PENDING[ev.sender_id] = {"action": "set_prefix"}
        return await _reply(ev, "<p>أرسل البادئة.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "✏ اللاحقة":
        PENDING[ev.sender_id] = {"action": "set_suffix"}
        return await _reply(ev, "<p>أرسل اللاحقة.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "⏰ تنسيق الوقت":
        PENDING[ev.sender_id] = {"action": "set_time_format"}
        return await _reply(ev, "<p>أرسل تنسيق الوقت (مثال: %H:%M %d/%m/%Y). أرسل '-' للإلغاء.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🔗 زر المصدر":
        return await _reply(ev, "<h2>🔗 زر المصدر</h2><table>"
                                f"<tr><td>الاسم</td><td>{pyhtml.escape(DATA['source_button'].get('text',''))}</td></tr>"
                                f"<tr><td>اللون</td><td>{DATA['source_button'].get('style')}</td></tr>"
                                f"<tr><td>الرابط</td><td>{pyhtml.escape(DATA['source_button'].get('url',''))}</td></tr>"
                                "</table>",
                            {"keyboard": [
                                [{"text": "✏ تغيير الاسم"}, {"text": "🔗 تغيير الرابط"}],
                                [{"text": "🎨 تغيير اللون"}],
                                [{"text": "🔙 رجوع"}],
                            ], "resize_keyboard": True})
    if text == "✏ تغيير الاسم":
        PENDING[ev.sender_id] = {"action": "src_text"}
        return await _reply(ev, "<p>أرسل الاسم.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🔗 تغيير الرابط":
        PENDING[ev.sender_id] = {"action": "src_url"}
        return await _reply(ev, "<p>أرسل الرابط.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🎨 تغيير اللون":
        return await _reply(ev, "<p>اختر اللون:</p>", {"keyboard": [[{"text": "🔵 أزرق"}, {"text": "🟢 أخضر"}], [{"text": "🔴 أحمر"}, {"text": "⚪ شفاف"}], [{"text": "🔙 رجوع"}]], "resize_keyboard": True})
    if text in ("🔵 أزرق", "🟢 أخضر", "🔴 أحمر", "⚪ شفاف"):
        m = {"🔵 أزرق": "primary", "🟢 أخضر": "success", "🔴 أحمر": "danger", "⚪ شفاف": "link"}
        DATA["source_button"]["style"] = m[text]
        mark_dirty()
        return await _reply(ev, "<p>تم التغيير</p>", kb_settings())
    if text == "🖼 صورة افتراضية":
        PENDING[ev.sender_id] = {"action": "set_image"}
        return await _reply(ev, "<p>أرسل صورة (سيتم استخدامها للأخبار التي لا تحتوي صورة). أرسل '-' للإلغاء.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🌐 الترجمة":
        DATA["translate"]["enabled"] = not DATA["translate"].get("enabled")
        mark_dirty()
        return await _reply(ev, f"<p>الترجمة: {'مفعّلة' if DATA['translate']['enabled'] else 'متوقفة'}</p>", kb_settings())
    if text == "📢 قنوات البث":
        extra = ", ".join(DATA["broadcast"].get("extra_channels", []))
        return await _reply(ev,
            "<h2>📢 قنوات البث</h2>"
            f"<p>القنوات الإضافية: {pyhtml.escape(extra) or '—'}</p>"
            f"<p>الاحتياطية: {pyhtml.escape(DATA['broadcast'].get('fallback_channel') or '—')}</p>",
            {"keyboard": [
                [{"text": "➕ إضافة قناة إضافية"}, {"text": "➕ قناة احتياطية"}],
                [{"text": "🗑 حذف كل القنوات"}],
                [{"text": "🔙 رجوع"}],
            ], "resize_keyboard": True})
    if text == "➕ إضافة قناة إضافية":
        PENDING[ev.sender_id] = {"action": "add_extra"}
        return await _reply(ev, "<p>أرسل @user القناة الإضافية.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "➕ قناة احتياطية":
        PENDING[ev.sender_id] = {"action": "set_fallback"}
        return await _reply(ev, "<p>أرسل @user القناة الاحتياطية.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if text == "🗑 حذف كل القنوات":
        DATA["broadcast"]["extra_channels"] = []
        DATA["broadcast"]["fallback_channel"] = ""
        mark_dirty()
        return await _reply(ev, "<p>تم الحذف</p>", kb_settings())

    if text == "🔙 رجوع":
        return await show_main(ev)

    await _reply(ev, "<p>اختر من الأزرار.</p>", kb_menu())


# ============================================================
# معالج الإدخالات
# ============================================================
async def _handle_pending(ev, st, text):
    action = st["action"]
    PENDING.pop(ev.sender_id, None)

    if action == "add_source":
        try:
            ent = await resolve_and_join(text)
            msg = await add_source(ent)
        except Exception as e:
            msg = f"❌ {pyhtml.escape(str(e)[:120])}"
        return await _reply(ev, f"<p>{msg}</p>", kb_sources())

    if action == "del_source":
        keys = list(DATA["sources"])
        target = None
        if text.isdigit() and 1 <= int(text) <= len(keys):
            target = keys[int(text) - 1]
        else:
            a = text.lstrip("@").lower()
            for k, v in DATA["sources"].items():
                if (v.get("username") or "").lower() == a or v["title"].lower() == a:
                    target = k
                    break
        if target:
            v = DATA["sources"].pop(target)
            DATA["baseline"].pop(target, None)
            DATA["seen"].pop(target, None)
            mark_dirty()
            return await _reply(ev, f"<p>حُذف: {pyhtml.escape(v['title'])}</p>", kb_sources())
        return await _reply(ev, "<p>لم أجد المصدر.</p>", kb_sources())

    if action == "bl_word":
        PENDING[ev.sender_id] = {"action": "bl_repl", "word": text.strip()}
        return await _reply(ev, f"<p>أرسل الرد البديل لكلمة <b>{pyhtml.escape(text)}</b> أو '-' للحذف فقط.</p>",
                            {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if action == "bl_repl":
        repl = "" if text.strip() == "-" else text.strip()
        DATA["blacklist"].append({"word": st["word"], "replacement": repl})
        mark_dirty()
        return await _reply(ev, "<p>✅ تمت الإضافة</p>", kb_content())

    if action == "rep_from":
        PENDING[ev.sender_id] = {"action": "rep_to", "from": text.strip()}
        return await _reply(ev, "<p>أرسل البديل.</p>", {"keyboard": [[{"text": "إلغاء"}]], "resize_keyboard": True})
    if action == "rep_to":
        DATA["replacements"].append({"from": st["from"], "to": text.strip()})
        mark_dirty()
        return await _reply(ev, "<p>✅ تمت الإضافة</p>", kb_content())

    if action == "color_word":
        PENDING[ev.sender_id] = {"action": "color_pick", "word": text.strip()}
        return await _reply(ev, "<p>اختر اللون:</p>",
                            {"keyboard": [[{"text": "🟡 أصفر"}, {"text": "🟢 أخضر"}], [{"text": "🔵 أزرق"}, {"text": "🔴 أحمر"}], [{"text": "إلغاء"}]], "resize_keyboard": True})
    if action == "color_pick":
        colors = {"🟡 أصفر": "#FFFF00", "🟢 أخضر": "#90EE90", "🔵 أزرق": "#ADD8E6", "🔴 أحمر": "#FFB6C1"}
        color = colors.get(text, "#FFFF00")
        DATA["keywords_color"].append({"word": st["word"], "color": color})
        mark_dirty()
        return await _reply(ev, "<p>✅ تمت الإضافة</p>", kb_content())

    if action == "set_prefix":
        DATA["prefix"] = "" if text.strip() == "-" else text
        mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())
    if action == "set_suffix":
        DATA["suffix"] = "" if text.strip() == "-" else text
        mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())
    if action == "set_time_format":
        DATA["time_format"] = "" if text.strip() == "-" else text
        mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())
    if action == "src_text":
        DATA["source_button"]["text"] = strip_emoji(text)[:64] or "المصدر"
        mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())
    if action == "src_url":
        url = text.strip()
        if re.fullmatch(r"@?[A-Za-z0-9_]{4,}", url):
            url = "https://t.me/" + url.lstrip("@")
        if url.startswith(("http://", "https://", "tg://")):
            DATA["source_button"]["url"] = url
            mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())
    if action == "set_image":
        DATA["default_image"] = "" if text.strip() == "-" else text.strip()
        mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())
    if action == "add_extra":
        ch = text.strip().lstrip("@")
        DATA["broadcast"]["extra_channels"].append(ch)
        mark_dirty()
        return await _reply(ev, "<p>✅ أُضيفت</p>", kb_settings())
    if action == "set_fallback":
        DATA["broadcast"]["fallback_channel"] = text.strip().lstrip("@")
        mark_dirty()
        return await _reply(ev, "<p>✅ تم</p>", kb_settings())

    return await show_main(ev)


# ============================================================
# استقبال الصورة الافتراضية
# ============================================================
async def image_handler(ev):
    if ev.sender_id not in ADMIN_IDS:
        return
    st = PENDING.get(ev.sender_id)
    if not st or st.get("action") != "set_image":
        return
    if not ev.photo:
        return
    try:
        p = await ev.download_media(file="/tmp/")
        if p:
            up = await client.upload_file(p)
            DATA["default_image"] = str(up)
            mark_dirty()
            os.remove(p)
            PENDING.pop(ev.sender_id, None)
            await _reply(ev, "<p>✅ تم حفظ الصورة الافتراضية</p>", kb_settings())
    except Exception as e:
        await _reply(ev, f"<p>❌ فشل: {pyhtml.escape(str(e))}</p>", kb_settings())


# ============================================================
# خادم Ping
# ============================================================
async def start_ping_server():
    async def alive(_):
        return web.Response(text="Bot is alive!")
    app = web.Application()
    app.router.add_get("/", alive)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    log.info(f"Ping server :{PORT}")


# ============================================================
# التشغيل
# ============================================================
def make_client(session):
    return TelegramClient(
        session, API_ID, API_HASH,
        connection_retries=-1, retry_delay=3, auto_reconnect=True,
        request_retries=5, flood_sleep_threshold=60,
    )


async def login_mode():
    if not (API_ID and API_HASH):
        print("ضع API_ID و API_HASH أولاً")
        return
    c = TelegramClient(StringSession(), API_ID, API_HASH)
    await c.start()
    print("\n===== SESSION_STRING =====\n")
    print(c.session.save())
    print("\n==========================\n")
    await c.disconnect()


async def main():
    global client, bot, TARGET_ENT, PREMIUM, DATA, LOCK
    LOCK = asyncio.Lock()

    if not (API_ID and API_HASH and SESSION_STRING):
        log.error("API_ID / API_HASH / SESSION_STRING ناقصة.")
        return

    DATA = load_local()
    remote = await gist_load()
    if remote:
        deep_merge(DATA, remote)
        log.info("تم تحميل البيانات من Gist")

    await start_ping_server()

    client = make_client(StringSession(SESSION_STRING))
    await client.start()
    me = await client.get_me()
    PREMIUM = bool(getattr(me, "premium", False))
    log.info(f"الحساب: {me.first_name} (premium={PREMIUM})")

    await client.get_dialogs()

    try:
        TARGET_ENT = await client.get_entity(TARGET)
    except Exception as e:
        log.error(f"لا يمكن الوصول إلى @{TARGET}: {e}")
        return

    client.add_event_handler(on_new, events.NewMessage())
    client.add_event_handler(on_album, events.Album())

    if BOT_TOKEN:
        try:
            bot = make_client(StringSession())
            await bot.start(bot_token=BOT_TOKEN)
            bot.add_event_handler(
                button_handler,
                events.NewMessage(from_users=list(ADMIN_IDS), func=lambda e: e.is_private),
            )
            bot.add_event_handler(
                image_handler,
                events.NewMessage(from_users=list(ADMIN_IDS),
                                  func=lambda e: e.is_private and e.photo is not None),
            )
            log.info("✅ بوت التحكم يعمل")
        except Exception as e:
            log.error(f"بوت التحكم فشل: {e}")

    asyncio.create_task(saver_loop())
    asyncio.create_task(poller())

    log.info(f"🚀 يعمل — المصادر: {len(DATA['sources'])} → @{TARGET}")
    await client.run_until_disconnected()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "login":
        asyncio.run(login_mode())
    else:
        asyncio.run(main())
