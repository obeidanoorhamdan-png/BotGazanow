# -*- coding: utf-8 -*-
"""
بوت نشر الأخبار لحظة بلحظة - الإصدار 8.0
Rich Messages + Premium Emojis + لوحة تحكم كاملة بالأزرار (بلا أوامر)
+ زر شفاف يظهر اسم القناة والهاشتاج (وليس في نص الرسالة)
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
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or 0)
GIST_ID = os.getenv("GIST_ID", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "10000"))

POLL_SECONDS = 30
POLL_MIN_AGE = 20
MAX_AGE_MIN = 30
DATA_FILE = Path("data.json")
HASHTAG = "#الصحفي_الغزاوي"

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
# أزرار Inline
# ============================================================
def ibtn(text: str, style: str = "primary", icon_key: str | None = None, **extra) -> dict:
    b = {"text": text, "style": style if style in VALID_STYLES else "primary"}
    if icon_key and icon_key in PREMIUM_EMOJI:
        b["icon_custom_emoji_id"] = PREMIUM_EMOJI[icon_key][0]
    b.update(extra)
    return b


def build_channel_button_inline() -> dict | None:
    """يبني زر URL القناة (شفاف) — يحمل اسم القناة والهاشتاج معاً."""
    cfg = DATA.get("channel_button", {})
    if not cfg.get("enabled", True):
        return None
    text = strip_emoji(cfg.get("text") or f"{HASHTAG} | @{TARGET}")
    if not text:
        text = f"{HASHTAG} | @{TARGET}"
    style = cfg.get("style", "link")
    if style not in VALID_STYLES:
        style = "link"
    url = cfg.get("url") or f"https://t.me/{TARGET}"
    return {"inline_keyboard": [[
        ibtn(text, style=style, icon_key="megaphone", url=url)
    ]]}


# ============================================================
# لوحة تحكم الأدمن — أزرار فقط بلا أوامر
# ============================================================
def build_admin_panel() -> dict:
    cfg = DATA.get("channel_button", {})
    enabled = cfg.get("enabled", True)
    cur_style = cfg.get("style", "link")

    # 4 ألوان في صف واحد، الأزرق هو المحدد حالياً
    color_row = []
    for s, label, icon in [
        ("primary", "أزرق", "info"),
        ("success", "أخضر", "check"),
        ("danger",  "أحمر", "x"),
        ("link",    "شفاف", "link"),
    ]:
        mark = "✓ " if cur_style == s else ""
        color_row.append(ibtn(mark + label, style=s, icon_key=icon,
                              callback_data=f"chbtn:style:{s}"))

    row2 = [
        ibtn("اسم الزر", "primary", "font", callback_data="chbtn:edit_text"),
        ibtn("رابط الزر", "primary", "link", callback_data="chbtn:edit_url"),
    ]
    row3 = [
        ibtn("إيقاف الزر" if enabled else "تفعيل الزر",
             "danger" if enabled else "success",
             "pause" if enabled else "play",
             callback_data="chbtn:toggle"),
        ibtn("معاينة", "primary", "eyes", callback_data="chbtn:preview"),
    ]
    row4 = [
        ibtn("رجوع", "primary", "back", callback_data="chbtn:main"),
    ]
    return {"inline_keyboard": [color_row, row2, row3, row4]}


def build_main_panel() -> dict:
    rows = [
        [ibtn("الحالة", "primary", "chart", callback_data="main:status"),
         ibtn("المصادر", "primary", "globe", callback_data="main:sources")],
        [ibtn("إيقاف" if DATA.get("enabled") else "تشغيل",
              "danger" if DATA.get("enabled") else "success",
              "pause" if DATA.get("enabled") else "play",
              callback_data="main:toggle")],
        [ibtn("زر القناة", "primary", "megaphone", callback_data="main:chbutton")],
        [ibtn("الكلمات الممنوعة", "primary", "ban", callback_data="main:blocks"),
         ibtn("إعدادات", "primary", "gear", callback_data="main:settings")],
    ]
    return {"inline_keyboard": rows}


async def send_main_panel(chat_id: int, message_id: int | None = None):
    enabled = DATA.get("enabled")
    s = DATA.get("stats", {})
    cfg = DATA.get("channel_button", {})
    html_panel = (
        f"<h2>{ce('crown')} لوحة التحكم</h2>"
        "<table>"
        f"<tr><td>الحالة</td><td>{'مفعّل' if enabled else 'متوقف'}</td></tr>"
        f"<tr><td>المصادر</td><td>{len(DATA.get('sources', {}))}</td></tr>"
        f"<tr><td>منشور</td><td>{s.get('posted', 0)}</td></tr>"
        f"<tr><td>أخطاء</td><td>{s.get('errors', 0)}</td></tr>"
        f"<tr><td>زر القناة</td><td>{'مفعّل' if cfg.get('enabled') else 'متوقف'} / {cfg.get('style')}</td></tr>"
        "</table>"
        "<p>اضغط أحد الأزرار أدناه للتحكم الكامل.</p>"
    )
    if message_id:
        return await edit_rich(chat_id, message_id, html_panel, reply_markup=build_main_panel())
    return await send_rich(chat_id, html_panel, reply_markup=build_main_panel())


async def send_chbutton_panel(chat_id: int, message_id: int | None = None):
    cfg = DATA.get("channel_button", {})
    text = pyhtml.escape(cfg.get("text") or f"{HASHTAG} | @{TARGET}")
    url = pyhtml.escape(cfg.get("url") or f"https://t.me/{TARGET}")
    html_panel = (
        f"<h2>{ce('megaphone')} إعدادات زر القناة</h2>"
        "<table>"
        f"<tr><td>الحالة</td><td>{'مفعّل' if cfg.get('enabled') else 'متوقف'}</td></tr>"
        f"<tr><td>النص</td><td>{text}</td></tr>"
        f"<tr><td>اللون</td><td>{cfg.get('style')}</td></tr>"
        f"<tr><td>الرابط</td><td>{url}</td></tr>"
        "</table>"
        "<p>اختر لوناً أو عدّل النص/الرابط عبر الأزرار.</p>"
    )
    if message_id:
        return await edit_rich(chat_id, message_id, html_panel, reply_markup=build_admin_panel())
    return await send_rich(chat_id, html_panel, reply_markup=build_admin_panel())


# ============================================================
# حذف الإيموجي العادي
# ============================================================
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


# ============================================================
# إزالة الهاشتاج واليوزر من نص الرسالة (يظهران في الزر فقط)
# ============================================================
MENTION_RE_STRIP = re.compile(r"(?<![\w/@.])@[A-Za-z][A-Za-z0-9_]{3,31}")
HASHTAG_STRIP = re.compile(r"(?<![\w/])#[\w\u0600-\u06FF_]+", re.UNICODE)


def remove_hashtags_and_mentions(text: str) -> str:
    if not text:
        return text
    out = MENTION_RE_STRIP.sub("", text)
    out = HASHTAG_STRIP.sub("", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


# ============================================================
# الحالة
# ============================================================
DEFAULT = {
    "sources": {},
    "baseline": {},
    "seen": {},
    "blacklist": [],
    "enabled": True,
    "dedup": True,
    "channel_button": {
        "enabled": True,
        "text": f"{HASHTAG} | @{TARGET}",
        "style": "link",
        "url": f"https://t.me/{TARGET}",
    },
    "stats": {"posted": 0, "skipped": 0, "errors": 0,
              "since": datetime.now().isoformat()},
}
DATA: dict = {}
DIRTY = False
LOCK = None
client: TelegramClient = None
bot: TelegramClient = None
TARGET_ENT = None
PREMIUM = False
RECENT_HASHES: dict = {}
PENDING_EDIT: dict = {}


def mark_dirty():
    global DIRTY
    DIRTY = True


def load_local():
    d = json.loads(json.dumps(DEFAULT))
    if DATA_FILE.exists():
        try:
            d.update(json.loads(DATA_FILE.read_text(encoding="utf-8")))
        except Exception as e:
            log.error(f"قراءة data.json فشلت: {e}")
    d.setdefault("channel_button", dict(DEFAULT["channel_button"]))
    for k, v in DEFAULT["channel_button"].items():
        d["channel_button"].setdefault(k, v)
    d.pop("signature", None)
    d.pop("append_signature", None)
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
# تنظيف HTML — التوسيع لحل مشكلة <strong>
# ============================================================
TG_HREF = re.compile(r"(?:t\.me|telegram\.me|telegram\.dog|^tg://)", re.I)
ANCHOR = re.compile(r'<a\s+href="([^"]*)"[^>]*>(.*?)</a>', re.S | re.I)
URL = re.compile(r'(?:https?://|tg://|www\.|(?:t|telegram)\.me/)[^\s<>"]+', re.I)
PROMO = re.compile(
    r"(اشترك|إشترك|اشتراك|تابعنا|تابعونا|انضم|انضموا|للانضمام|قناتنا|رابط|للمزيد|"
    r"المصدر|مصدر|للتواصل|للاعلان|للإعلان|join|subscribe|follow|source|via)",
    re.I,
)
MARK = "\x00"

# كل الوسوم المسموحة في Rich HTML + مرادفاتها
KNOWN_TAGS = re.compile(
    r"</?(b|strong|i|em|u|ins|s|strike|del|code|pre|a|mark|sub|sup|blockquote|"
    r"h[1-6]|p|ul|ol|li|details|summary|table|tr|td|th|caption|figure|figcaption|"
    r"img|video|audio|hr|aside|footer|cite|tg-spoiler|tg-emoji|tg-time|tg-math|"
    r"tg-collage|tg-slideshow|tg-map|tg-thinking)\b",
    re.I,
)

# توحيد المرادفات إلى وسوم Rich المعتمدة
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


# ============================================================
# تحويل نص → Rich HTML (محسّن)
# ============================================================
def to_rich_html(raw: str) -> str:
    if not raw:
        return ""
    body = raw
    # إن لم يحتوِ أي وسم معروف نهرّب النص
    if not KNOWN_TAGS.search(body):
        body = pyhtml.escape(body)
    else:
        body = normalize_tags(body)

    # نحفظ وسوم tg-emoji مؤقتاً قبل حذف الإيموجي العادي
    saved = []
    def _save(m):
        saved.append(m.group(0))
        return f"\x01{len(saved)-1}\x01"
    body = re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji>", _save, body, flags=re.S | re.I)
    body = strip_emoji(body)
    def _restore(m):
        return saved[int(m.group(1))]
    body = re.sub(r"\x01(\d+)\x01", _restore, body)

    # تقسيم إلى بلوكات
    lines = [ln.rstrip() for ln in body.split("\n")]
    blocks: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i].strip()
        if not ln:
            i += 1
            continue
        bare = re.sub(r"<[^>]+>", "", ln)
        # عنوان قصير
        if len(bare) <= 90 and not re.search(r"[.!؟?]$", bare) and i + 1 < n and lines[i + 1].strip():
            blocks.append(f"<h2>{ln}</h2>")
            i += 1
            continue
        # قائمة نقطية
        if re.match(r"^[\-\•\*]\s+", ln):
            items = []
            while i < n and re.match(r"^[\-\•\*]\s+", lines[i].strip()):
                items.append(f'<li><p>{re.sub(r"^[\-\•\*]\s+", "", lines[i].strip())}</p></li>')
                i += 1
            blocks.append("<ul>" + "".join(items) + "</ul>")
            continue
        # قائمة مرقّمة
        if re.match(r"^\d+[\.\)]\s+", ln):
            items = []
            while i < n and re.match(r"^\d+[\.\)]\s+", lines[i].strip()):
                items.append(f'<li><p>{re.sub(r"^\d+[\.\)]\s+", "", lines[i].strip())}</p></li>')
                i += 1
            blocks.append("<ol>" + "".join(items) + "</ol>")
            continue
        # فقرة
        para = [ln]
        i += 1
        while i < n and lines[i].strip() and not re.match(r"^[\-\•\*]\s+|^\d+[\.\)]\s+", lines[i]):
            para.append(lines[i].strip())
            i += 1
        blocks.append("<p>" + " ".join(para) + "</p>")
    return "".join(blocks) if blocks else f"<p>{body}</p>"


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


async def _tg_send(html_text: str, reply_markup=None):
    return await safe(lambda: client.send_message(
        TARGET_ENT, html_text[:4096], parse_mode="html",
        link_preview=False, buttons=reply_markup))


async def _tg_send_media(msgs, caption_html: str, reply_markup=None):
    files = msgs if len(msgs) > 1 else msgs[0]
    caps = ([caption_html] + [""] * (len(msgs) - 1)) if len(msgs) > 1 else caption_html
    try:
        await safe(lambda: client.send_file(
            TARGET_ENT, files, caption=caps, parse_mode="html",
            buttons=reply_markup))
    except Exception as e:
        log.warning(f"إرسال وسائط فشل ({e}) → رفع يدوي")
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
                    await _tg_send(caption_html, reply_markup)
                return
            single = len(temp_files) == 1
            await safe(lambda: client.send_file(
                TARGET_ENT,
                temp_files if not single else temp_files[0],
                caption=caps if not single else caption_html,
                parse_mode="html",
                buttons=reply_markup,
            ))
        finally:
            for p in temp_files:
                if os.path.exists(p):
                    os.remove(p)


async def send_text(html_text: str, reply_markup=None):
    rich = to_rich_html(html_text)
    if BOT_TOKEN:
        try:
            res = await send_rich(f"@{TARGET}", rich, reply_markup=reply_markup)
            if res.get("ok"):
                return res
            log.warning(f"Rich فشل ({res.get('description')}) → fallback")
        except Exception as e:
            log.warning(f"Rich استثناء ({e}) → fallback")
    return await _tg_send(html_text, reply_markup)


async def send_media(msgs, caption_html: str, reply_markup=None):
    if not BOT_TOKEN:
        return await _tg_send_media(msgs, caption_html, reply_markup)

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
            elif getattr(m, "document", None):
                media_items.append({"id": mid, "media": {"type": "document", "media": str(m.document.id)}})
                html_media_blocks.append(f'<figure><a href="tg://document?id={mid}">document</a></figure>')
        except Exception:
            continue

    if media_items:
        cap = to_rich_html(caption_html) if caption_html else ""
        rich_html = "".join(html_media_blocks) + (f"<p>{cap}</p>" if cap else "")
        try:
            res = await send_rich(f"@{TARGET}", rich_html, media=media_items, reply_markup=reply_markup)
            if res.get("ok"):
                return res
            log.warning(f"Rich media فشل ({res.get('description')}) → fallback")
        except Exception as e:
            log.warning(f"Rich media استثناء ({e}) → fallback")
    return await _tg_send_media(msgs, caption_html, reply_markup)


async def publish(chat_id, msgs):
    text_msg = next((m for m in msgs if m.raw_text), None)
    raw = text_msg.raw_text if text_msg else ""
    low = raw.lower()

    for w in DATA["blacklist"]:
        if w and w in low:
            DATA["stats"]["skipped"] += 1
            log.info(f"تخطي (كلمة ممنوعة: {w})")
            return

    html_text = ""
    if text_msg:
        h = tl_html.unparse(text_msg.raw_text, text_msg.entities or [])
        h = normalize_tags(h)              # <strong> -> <b> وغيرها
        html_text = clean_html(h)
        html_text = strip_emoji(html_text)
        html_text = remove_hashtags_and_mentions(html_text)  # حذف الهاشتاج واليوزر

    media_msgs = [
        m for m in msgs
        if m.media and not isinstance(m.media, (types.MessageMediaWebPage,
                                                types.MessageMediaPoll,
                                                types.MessageMediaUnsupported))
    ]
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
                log.info("تخطي (خبر مكرر)")
                return
            RECENT_HASHES[hh] = now

    final = html_text.strip()
    channel_kb = build_channel_button_inline()

    limit = 4096 if PREMIUM else 1024
    if media_msgs:
        plain_len = len(tl_html.parse(final)[0]) if final else 0
        if plain_len <= limit:
            await send_media(media_msgs, final, reply_markup=channel_kb)
        else:
            await send_media(media_msgs, "", reply_markup=channel_kb)
            await send_text(final, reply_markup=channel_kb)
    else:
        await send_text(final, reply_markup=channel_kb)

    DATA["stats"]["posted"] += 1
    mark_dirty()
    src = DATA["sources"].get(str(chat_id), {}).get("title", chat_id)
    log.info(f"نُشر من: {src}")


async def handle_group(chat_id, msgs):
    key = str(chat_id)
    if not DATA["enabled"] or key not in DATA["sources"]:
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
            await publish(chat_id, new)
        except Exception as e:
            DATA["stats"]["errors"] += 1
            log.error(f"فشل النشر: {e}", exc_info=True)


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
    while True:
        await asyncio.sleep(POLL_SECONDS)
        try:
            if not client.is_connected():
                await client.connect()
            now = datetime.now(timezone.utc)
            for key in list(DATA["sources"]):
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
        return "هذا ليس قناة/مجموعة"
    pid = utils.get_peer_id(ent)
    key = str(pid)
    title = getattr(ent, "title", str(pid))
    if getattr(ent, "username", None) and ent.username.lower() == TARGET.lower():
        return "لا يمكن إضافة قناتك الخاصة كمصدر"
    if key in DATA["sources"]:
        return f"موجودة مسبقاً: {pyhtml.escape(title)}"
    last = await client.get_messages(ent, limit=1)
    DATA["baseline"][key] = last[0].id if last else 0
    DATA["sources"][key] = {"title": title, "username": getattr(ent, "username", None)}
    mark_dirty()
    return f"أُضيفت: <b>{pyhtml.escape(title)}</b>"


# ============================================================
# زر الدخول إلى لوحة التحكم (يظهر في ReplyKeyboard)
# ============================================================
def build_reply_menu() -> dict:
    return {
        "keyboard": [[
            {"text": "لوحة التحكم"},
        ]],
        "resize_keyboard": True,
        "is_persistent": True,
        "input_field_placeholder": "اضغط لوحة التحكم",
    }


# ============================================================
# معالج الأوامر/الأزرار النصية
# ============================================================
async def admin_handler(ev):
    text = (ev.raw_text or "").strip()

    # تعديل نص الزر أو رابطه
    if ev.sender_id in PENDING_EDIT and not text.startswith("/"):
        field = PENDING_EDIT.pop(ev.sender_id)
        cfg = DATA.setdefault("channel_button", {})
        clean = strip_emoji(text).strip()
        if not clean:
            await ev.reply("لم يتم التعديل (فارغ)")
            return
        if field == "text":
            cfg["text"] = clean[:64]
            mark_dirty()
            await ev.reply(f"تم تحديث اسم الزر إلى: {pyhtml.escape(cfg['text'])}")
            return await send_chbutton_panel(ev.chat_id)
        else:
            url = clean
            if re.fullmatch(r"@?[A-Za-z0-9_]{4,}", url):
                url = "https://t.me/" + url.lstrip("@")
            cfg["url"] = url
            mark_dirty()
            await ev.reply(f"تم تحديث رابط الزر إلى: {pyhtml.escape(url)}")
            return await send_chbutton_panel(ev.chat_id)

    # إعادة توجيه لإضافة مصدر
    fw = ev.message.fwd_from
    if fw and fw.from_id and isinstance(fw.from_id, types.PeerChannel):
        try:
            ent = await ev.client.get_entity(fw.from_id)
            if ev.client is bot:
                if not getattr(ent, "username", None):
                    await ev.reply("القناة بلا يوزر")
                    return
                ent = await resolve_and_join(ent.username)
            else:
                ent = await resolve_and_join(f"@{ent.username}") if getattr(ent, "username", None) else ent
            msg = await add_source(ent)
            await ev.reply(msg, parse_mode="html")
            return
        except Exception as e:
            await ev.reply(f"تعذّرت الإضافة: {pyhtml.escape(str(e))}")
            return

    # فتح اللوحة
    if text in ("لوحة التحكم", "/start", "/panel", "/button", "/btn"):
        return await send_main_panel(ev.chat_id)

    # الأوامر النصية الأخرى تبقى متاحة لكنها ليست الطريقة الأساسية
    if not text.startswith("/"):
        return
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().split("@")[0]
    arg = arg.strip()

    if cmd == "/add":
        tokens = [t for t in re.split(r"[\s,]+", arg) if t]
        if not tokens:
            await ev.reply("أرسل: /add @channel")
            return
        res = []
        for t in tokens:
            try:
                ent = await resolve_and_join(t)
                res.append(await add_source(ent))
            except Exception as e:
                res.append(f"{pyhtml.escape(t)}: {pyhtml.escape(str(e))[:80]}")
        await ev.reply("\n".join(res), parse_mode="html")
        return

    if cmd == "/remove":
        keys = list(DATA["sources"])
        target_key = None
        if arg.isdigit() and 1 <= int(arg) <= len(keys):
            target_key = keys[int(arg) - 1]
        else:
            a = arg.lstrip("@").lower()
            for k, v in DATA["sources"].items():
                if (v.get("username") or "").lower() == a or v["title"].lower() == a or k == arg:
                    target_key = k
        if not target_key:
            await ev.reply("لم أجد المصدر")
            return
        v = DATA["sources"].pop(target_key)
        DATA["baseline"].pop(target_key, None)
        DATA["seen"].pop(target_key, None)
        mark_dirty()
        await ev.reply(f"حُذف: {pyhtml.escape(v['title'])}")
        return


# ============================================================
# معالج Callbacks لوحة التحكم
# ============================================================
async def callback_handler(ev):
    data = ev.data.decode("utf-8", errors="ignore") if ev.data else ""
    if not data:
        return await ev.answer()

    # قائمة رئيسية
    if data == "main:status":
        await ev.answer("الحالة")
        return await send_main_panel(ev.chat_id, ev.message_id)
    if data == "main:sources":
        await ev.answer("المصادر")
        rows = []
        for i, (k, v) in enumerate(DATA["sources"].items(), 1):
            u = f"@{v['username']}" if v.get("username") else "(خاصة)"
            rows.append(f"<tr><td>{i}</td><td>{pyhtml.escape(v['title'])}</td><td>{pyhtml.escape(u)}</td></tr>")
        html_text = ("<h2>المصادر</h2>"
                     "<table><tr><th>#</th><th>العنوان</th><th>اليوزر</th></tr>"
                     + "".join(rows) + "</table>") if rows else "<p>لا توجد مصادر</p>"
        return await edit_rich(
            ev.chat_id, ev.message_id, html_text,
            reply_markup={"inline_keyboard": [[
                ibtn("رجوع", "primary", "back", callback_data="main:back")
            ]]},
        )
    if data == "main:toggle":
        DATA["enabled"] = not DATA.get("enabled", True)
        mark_dirty()
        await ev.answer("مفعّل" if DATA["enabled"] else "متوقف")
        return await send_main_panel(ev.chat_id, ev.message_id)
    if data == "main:chbutton":
        await ev.answer("زر القناة")
        return await send_chbutton_panel(ev.chat_id, ev.message_id)
    if data == "main:blocks":
        await ev.answer("الكلمات")
        words = DATA.get("blacklist", [])
        html_text = ("<h2>الكلمات الممنوعة</h2><p>"
                     + (pyhtml.escape(", ".join(words)) if words else "لا توجد كلمات")
                     + "</p>")
        return await edit_rich(
            ev.chat_id, ev.message_id, html_text,
            reply_markup={"inline_keyboard": [[
                ibtn("رجوع", "primary", "back", callback_data="main:back")
            ]]},
        )
    if data == "main:settings":
        await ev.answer("الإعدادات")
        html_text = "<h2>الإعدادات</h2><p>قريباً</p>"
        return await edit_rich(
            ev.chat_id, ev.message_id, html_text,
            reply_markup={"inline_keyboard": [[
                ibtn("رجوع", "primary", "back", callback_data="main:back")
            ]]},
        )
    if data == "main:back":
        await ev.answer()
        return await send_main_panel(ev.chat_id, ev.message_id)

    # زر القناة
    if data.startswith("chbtn:"):
        action = data.split(":", 1)[1]
        cfg = DATA.setdefault("channel_button", {})

        if action.startswith("style:"):
            s = action.split(":", 1)[1]
            if s in VALID_STYLES:
                cfg["style"] = s
                mark_dirty()
                await ev.answer(f"اللون: {s}")
                return await send_chbutton_panel(ev.chat_id, ev.message_id)
            await ev.answer("لون غير صالح")
            return

        if action == "toggle":
            cfg["enabled"] = not cfg.get("enabled", True)
            mark_dirty()
            await ev.answer("مفعّل" if cfg["enabled"] else "متوقف")
            return await send_chbutton_panel(ev.chat_id, ev.message_id)

        if action == "edit_text":
            PENDING_EDIT[ev.sender_id] = "text"
            await ev.answer("أرسل اسم الزر الجديد", alert=True)
            return
        if action == "edit_url":
            PENDING_EDIT[ev.sender_id] = "url"
            await ev.answer("أرسل رابط الزر الجديد", alert=True)
            return
        if action == "preview":
            await ev.answer("جارٍ المعاينة...")
            try:
                await send_text("<p>معاينة الزر الشفاف:</p>",
                                reply_markup=build_channel_button_inline())
            except Exception as e:
                log.warning(f"preview: {e}")
            return
        if action == "main":
            await ev.answer()
            return await send_main_panel(ev.chat_id, ev.message_id)

    await ev.answer()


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
        print("ضع API_ID و API_HASH في متغيرات البيئة أولاً")
        return
    c = TelegramClient(StringSession(), API_ID, API_HASH)
    await c.start()
    print("\n===== SESSION_STRING (احفظه سرّياً) =====\n")
    print(c.session.save())
    print("\n==========================================\n")
    await c.disconnect()


async def main():
    global client, bot, TARGET_ENT, PREMIUM, DATA, LOCK
    LOCK = asyncio.Lock()

    if not (API_ID and API_HASH and SESSION_STRING):
        log.error("API_ID / API_HASH / SESSION_STRING ناقصة. شغّل: python bot.py login")
        return

    DATA = load_local()
    remote = await gist_load()
    if remote:
        DATA.update(remote)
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
    client.add_event_handler(admin_handler, events.NewMessage(chats="me"))

    if BOT_TOKEN:
        try:
            bot = make_client(StringSession())
            await bot.start(bot_token=BOT_TOKEN)
            bot.add_event_handler(
                admin_handler,
                events.NewMessage(from_users=ADMIN_ID, func=lambda e: e.is_private),
            )
            bot.add_event_handler(
                callback_handler,
                events.CallbackQuery(from_users=ADMIN_ID),
            )
            log.info("بوت التحكم يعمل")
        except Exception as e:
            log.error(f"بوت التحكم فشل: {e}")

    asyncio.create_task(saver_loop())
    asyncio.create_task(poller())

    log.info(f"يعمل — المصادر: {len(DATA['sources'])} → @{TARGET}")
    await client.run_until_disconnected()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "login":
        asyncio.run(login_mode())
    else:
        asyncio.run(main())
