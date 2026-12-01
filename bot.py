# -*- coding: utf-8 -*-
"""
بوت نشر الأخبار لحظة بلحظة - الإصدار 7.5
Rich Messages + Premium Emojis + حذف الإيموجي العادي
+ ReplyKeyboardMarkup + Inline URL Button قابل للتخصيص من الأدمن
+ استبدال كل الهاشتاجات بـ #الصحفي_الغزاوي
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
# الإعدادات (متغيرات البيئة)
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

# ألوان الزر المسموحة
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
}


def ce(key: str) -> str:
    item = PREMIUM_EMOJI.get(key)
    if not item or not BOT_TOKEN:
        return ""
    eid, fallback = item
    return f'<tg-emoji emoji-id="{eid}">{fallback}</tg-emoji>'


# ============================================================
# Rich Messages helpers (Bot API 10.3+)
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
# أزرار InlineKeyboardMarkup (تعمل مع الألوان الآن)
# ============================================================
def make_inline_btn(text: str, style: str = "primary",
                    icon_key: str | None = None, **extra) -> dict:
    """زر InlineKeyboard مع style و icon_custom_emoji_id."""
    b = {"text": text, "style": style if style in VALID_STYLES else "primary"}
    if icon_key and icon_key in PREMIUM_EMOJI:
        b["icon_custom_emoji_id"] = PREMIUM_EMOJI[icon_key][0]
    b.update(extra)  # url / callback_data / web_app ...
    return b


def build_channel_button_inline() -> dict | None:
    """يبني InlineKeyboardMarkup يحوي زر URL قناة الأدمن (إن مفعّل)."""
    cfg = DATA.get("channel_button", {})
    if not cfg.get("enabled", True):
        return None
    text = strip_emoji(cfg.get("text") or f"@{TARGET}")
    style = cfg.get("style", "primary")
    if style not in VALID_STYLES:
        style = "primary"
    url = cfg.get("url") or f"https://t.me/{TARGET}"
    btn = make_inline_btn(text, style=style, icon_key="megaphone", url=url)
    return {"inline_keyboard": [[btn]]}


# ============================================================
# لوحة تحكم الأدمن (Inline)
# ============================================================
def build_admin_panel() -> dict:
    cfg = DATA.get("channel_button", {})
    enabled = cfg.get("enabled", True)
    current_style = cfg.get("style", "primary")
    current_text = cfg.get("text") or f"@{TARGET}"
    current_url = cfg.get("url") or f"https://t.me/{TARGET}"

    style_btns = [
        make_inline_btn(
            ("● " if current_style == s else "") + label,
            style=s,
            icon_key=icon,
            callback_data=f"chbtn:style:{s}",
        )
        for s, label, icon in [
            ("primary", "أزرق", "info"),
            ("success", "أخضر", "check"),
            ("danger",  "أحمر", "x"),
            ("link",    "شفاف", "link"),
        ]
    ]
    row1 = style_btns
    row2 = [
        make_inline_btn("تعديل النص", "primary", "pencil_alt", callback_data="chbtn:edit_text"),
        make_inline_btn("تعديل الرابط", "primary", "link", callback_data="chbtn:edit_url"),
    ]
    row3 = [
        make_inline_btn(
            "إيقاف الزر" if enabled else "تفعيل الزر",
            "danger" if enabled else "success",
            "pause" if enabled else "play",
            callback_data="chbtn:toggle",
        ),
        make_inline_btn("معاينة", "primary", "eyes", callback_data="chbtn:preview"),
    ]
    return {"inline_keyboard": [row1, row2, row3]}


async def send_admin_panel(chat_id: int, message_id: int | None = None):
    cfg = DATA.get("channel_button", {})
    enabled = cfg.get("enabled", True)
    style = cfg.get("style", "primary")
    text = pyhtml.escape(cfg.get("text") or f"@{TARGET}")
    url = pyhtml.escape(cfg.get("url") or f"https://t.me/{TARGET}")
    html_panel = (
        "<h2>إعدادات زر القناة</h2>"
        "<table>"
        f"<tr><td>الحالة</td><td>{'مفعّل' if enabled else 'متوقف'}</td></tr>"
        f"<tr><td>النص</td><td>{text}</td></tr>"
        f"<tr><td>اللون</td><td>{style}</td></tr>"
        f"<tr><td>الرابط</td><td>{url}</td></tr>"
        "</table>"
        "<p>اختر اللون، أو عدّل النص/الرابط عبر الأزرار أدناه.</p>"
    )
    markup = build_admin_panel()
    if message_id:
        return await edit_rich(chat_id, message_id, html_panel, reply_markup=markup)
    return await send_rich(chat_id, html_panel, reply_markup=markup)


# ============================================================
# حذف كل الإيموجي العادي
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
# استبدال الهاشتاجات
# ============================================================
HASHTAG_RE = re.compile(r"(?<![\w/])#([\w\u0600-\u06FF_]+)", re.UNICODE)


def replace_hashtags(text: str) -> str:
    if not text:
        return text
    replaced = HASHTAG_RE.sub(HASHTAG, text)
    replaced = re.sub(
        rf"(?:{re.escape(HASHTAG)}\s*){{2,}}",
        HASHTAG + " ",
        replaced,
    )
    if HASHTAG not in replaced:
        replaced = replaced.rstrip() + "\n\n" + HASHTAG
    return replaced.strip()


# ============================================================
# الحالة
# ============================================================
DEFAULT = {
    "sources": {},
    "baseline": {},
    "seen": {},
    "signature": f"@{TARGET}",
    "append_signature": True,
    "blacklist": [],
    "enabled": True,
    "dedup": True,
    "channel_button": {
        "enabled": True,
        "text": f"@{TARGET}",
        "style": "primary",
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
PENDING_EDIT: dict = {}  # admin_id -> "text" | "url"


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
    # تأكد من وجود channel_button كامل
    d.setdefault("channel_button", dict(DEFAULT["channel_button"]))
    for k, v in DEFAULT["channel_button"].items():
        d["channel_button"].setdefault(k, v)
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


def clean_html(h: str) -> str:
    def anchor_sub(m):
        href, inner = m.group(1), m.group(2)
        return MARK if TG_HREF.search(href) else inner

    h = ANCHOR.sub(anchor_sub, h)
    h = URL.sub(MARK, h)
    h = MENTION.sub(MARK, h)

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
# تحويل نص خام إلى HTML غني
# ============================================================
KNOWN_TAGS = re.compile(
    r"</?(b|i|u|s|code|pre|a|mark|blockquote|h[1-6]|p|ul|ol|li|details|summary|"
    r"table|tr|td|th|figure|figcaption|tg-emoji|tg-spoiler)\b",
    re.I,
)


def to_rich_html(raw_html_or_text: str) -> str:
    if not raw_html_or_text:
        return ""
    body = raw_html_or_text
    if not KNOWN_TAGS.search(body):
        body = pyhtml.escape(body)

    saved = []
    def _save(m):
        saved.append(m.group(0))
        return f"\x01{len(saved)-1}\x01"
    body = re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji>", _save, body, flags=re.S | re.I)
    body = strip_emoji(body)
    def _restore(m):
        return saved[int(m.group(1))]
    body = re.sub(r"\x01(\d+)\x01", _restore, body)

    lines = [ln.strip() for ln in body.split("\n")]
    blocks: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        ln = lines[i]
        if not ln:
            i += 1
            continue
        bare = re.sub(r"<[^>]+>", "", ln)
        if len(bare) <= 80 and not re.search(r"[.!؟?]$", bare) and i + 1 < n and lines[i + 1].strip():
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
        html_text = clean_html(h)
        html_text = strip_emoji(html_text)
        html_text = replace_hashtags(html_text)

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

    # التوقيع اختياري، الزر الشفاف يأخذ مكانه
    sig_raw = DATA["signature"] if DATA["append_signature"] else ""
    sig = strip_emoji(sig_raw) if sig_raw else ""
    final = (html_text + ("\n\n" + sig if sig else "")).strip() if html_text else sig
    final = strip_emoji(final)
    final = replace_hashtags(final)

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
                    groups.setdefault(m.grouped_id or f"s{m.id}", [m])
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


HELP = (
    "<h2>الأوامر</h2>"
    "<p>أرسل يوزر/رابط قناة بعد <code>/add</code> (يمكن عدة قنوات). "
    "أو أعد توجيه أي رسالة من القناة إلى هنا.</p>"
    "<ul>"
    "<li><p><code>/remove 2</code> أو <code>/remove @user</code></p></li>"
    "<li><p><code>/list</code> قائمة المصادر</p></li>"
    "<li><p><code>/status</code> الحالة والإحصائيات</p></li>"
    "<li><p><code>/pause</code> / <code>/resume</code> إيقاف/تشغيل</p></li>"
    "<li><p><code>/sig نص</code> تغيير التوقيع | <code>/sigoff</code> | <code>/sigon</code></p></li>"
    "<li><p><code>/block كلمة</code> | <code>/unblock كلمة</code> | <code>/blocks</code></p></li>"
    "<li><p><code>/dedup on|off</code> منع تكرار الأخبار</p></li>"
    "<li><p><code>/button</code> لوحة إعدادات زر القناة (لون/اسم/رابط)</p></li>"
    "<li><p><code>/test</code> نشر رسالة تجريبية</p></li>"
    "</ul>"
)


# ============================================================
# ترجمة أزرار ReplyKeyboard إلى أوامر
# ============================================================
BUTTON_TO_COMMAND = {
    "المصادر":           "/list",
    "الحالة":            "/status",
    "إيقاف":             "/pause",
    "تشغيل":             "/resume",
    "توقيع":             "/sig",
    "الكلمات الممنوعة":  "/blocks",
    "مساعدة":            "/start",
    "زر القناة":         "/button",
}


# ============================================================
# معالج الأوامر
# ============================================================
async def admin_handler(ev):
    async def r(t, markup=None):
        try:
            if BOT_TOKEN:
                res = await send_rich(ev.chat_id, to_rich_html(t), reply_markup=markup)
                if res.get("ok"):
                    return
        except Exception:
            pass
        await ev.reply(strip_emoji(t), parse_mode="html",
                       link_preview=False, buttons=markup)

    text = (ev.raw_text or "").strip()

    # معالجة رد الأدمن على طلب تعديل النص/الرابط
    if ev.sender_id in PENDING_EDIT and not text.startswith("/"):
        field = PENDING_EDIT.pop(ev.sender_id)
        cfg = DATA.setdefault("channel_button", {})
        clean = strip_emoji(text).strip()
        if not clean:
            return await r("لم يتم التعديل (فارغ)")
        if field == "text":
            cfg["text"] = clean[:64]
            await r(f"تم تحديث النص إلى: <b>{pyhtml.escape(cfg['text'])}</b>")
        else:
            if not (clean.startswith("http://") or clean.startswith("https://") or clean.startswith("tg://")):
                if re.fullmatch(r"@?[A-Za-z0-9_]{4,}", clean):
                    clean = "https://t.me/" + clean.lstrip("@")
                else:
                    return await r("الرابط غير صالح. مثال: https://t.me/YourChannel")
            cfg["url"] = clean
            await r(f"تم تحديث الرابط إلى: <code>{pyhtml.escape(clean)}</code>")
        mark_dirty()
        return await send_admin_panel(ev.chat_id)

    fw = ev.message.fwd_from

    # أزرار ReplyKeyboard
    if text in BUTTON_TO_COMMAND:
        text = BUTTON_TO_COMMAND[text] + " "

    if fw and fw.from_id and isinstance(fw.from_id, types.PeerChannel):
        try:
            ent = await ev.client.get_entity(fw.from_id)
            if ev.client is bot:
                if not getattr(ent, "username", None):
                    return await r("القناة بلا يوزر. أعد التوجيه في الرسائل المحفوظة بحسابك.")
                ent = await resolve_and_join(ent.username)
            else:
                ent = await resolve_and_join(f"@{ent.username}") if getattr(ent, "username", None) else ent
            return await r(await add_source(ent))
        except Exception as e:
            return await r(f"تعذّرت الإضافة: {pyhtml.escape(str(e))}")

    if not text.startswith("/"):
        return
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().split("@")[0]
    arg = arg.strip()

    if cmd in ("/start", "/help"):
        return await r(HELP)

    if cmd == "/add":
        tokens = [t for t in re.split(r"[\s,]+", arg) if t]
        if not tokens:
            return await r("أرسل: <code>/add @channel</code> أو أعد توجيه رسالة")
        res = []
        for t in tokens:
            try:
                ent = await resolve_and_join(t)
                res.append(await add_source(ent))
            except Exception as e:
                res.append(f"{pyhtml.escape(t)}: {pyhtml.escape(str(e))[:80]}")
        return await r("\n".join(res))

    if cmd == "/list":
        if not DATA["sources"]:
            return await r("لا توجد مصادر بعد.")
        rows = []
        for i, (k, v) in enumerate(DATA["sources"].items(), 1):
            u = f"@{v['username']}" if v.get("username") else "(خاصة)"
            rows.append(f"<tr><td>{i}</td><td>{pyhtml.escape(v['title'])}</td><td>{pyhtml.escape(u)}</td></tr>")
        return await r("<h2>المصادر</h2><table><tr><th>#</th><th>العنوان</th><th>اليوزر</th></tr>" + "".join(rows) + "</table>")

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
            return await r("لم أجد المصدر")
        v = DATA["sources"].pop(target_key)
        DATA["baseline"].pop(target_key, None)
        DATA["seen"].pop(target_key, None)
        mark_dirty()
        return await r(f"حُذف: {pyhtml.escape(v['title'])}")

    if cmd == "/status":
        s = DATA["stats"]
        perm = "؟"
        try:
            p = await client.get_permissions(TARGET_ENT)
            perm = "يملك صلاحية النشر" if (p.is_creator or (p.is_admin and p.post_messages)) else "لا يملك صلاحية النشر"
        except Exception as e:
            perm = pyhtml.escape(str(e))[:60]
        cfg = DATA.get("channel_button", {})
        rows = [
            ("التشغيل", "مفعّل" if DATA["enabled"] else "متوقف"),
            ("المصادر", str(len(DATA["sources"]))),
            ("القناة", f"@{TARGET} — {perm}"),
            ("منشور", str(s["posted"])),
            ("متخطى", str(s["skipped"])),
            ("أخطاء", str(s["errors"])),
            ("التوقيع", "مفعّل" if DATA["append_signature"] else "معطّل"),
            ("منع التكرار", "نعم" if DATA["dedup"] else "لا"),
            ("Gist", "نعم" if (GIST_ID and GITHUB_TOKEN) else "لا"),
            ("Rich API", "مفعّل" if BOT_TOKEN else "معطّل"),
            ("هاشتاج", HASHTAG),
            ("زر القناة", f"{'مفعّل' if cfg.get('enabled') else 'متوقف'} / {cfg.get('style')}"),
        ]
        body = "".join(f"<tr><td>{k}</td><td>{pyhtml.escape(v)}</td></tr>" for k, v in rows)
        return await r("<h2>الحالة</h2><table>" + body + "</table>")

    if cmd == "/pause":
        DATA["enabled"] = False
        mark_dirty()
        return await r("تم الإيقاف")
    if cmd == "/resume":
        DATA["enabled"] = True
        mark_dirty()
        return await r("تم التشغيل")
    if cmd == "/sig":
        if not arg:
            return await r("اكتب: <code>/sig @Journalist_Gazan</code>")
        DATA["signature"] = strip_emoji(arg)
        mark_dirty()
        return await r("تم تغيير التوقيع")
    if cmd == "/sigoff":
        DATA["append_signature"] = False
        mark_dirty()
        return await r("التوقيع معطّل")
    if cmd == "/sigon":
        DATA["append_signature"] = True
        mark_dirty()
        return await r("التوقيع مفعّل")
    if cmd == "/block":
        w = arg.lower()
        if w and w not in DATA["blacklist"]:
            DATA["blacklist"].append(w)
            mark_dirty()
        return await r(f"أُضيفت: {pyhtml.escape(w)}")
    if cmd == "/unblock":
        w = arg.lower()
        if w in DATA["blacklist"]:
            DATA["blacklist"].remove(w)
            mark_dirty()
        return await r("تم")
    if cmd == "/blocks":
        return await r(", ".join(DATA["blacklist"]) or "لا توجد كلمات")
    if cmd == "/dedup":
        DATA["dedup"] = arg.lower() != "off"
        mark_dirty()
        return await r(f"منع التكرار: {'نعم' if DATA['dedup'] else 'لا'}")

    # ===== أوامر زر القناة =====
    if cmd in ("/button", "/btn"):
        return await send_admin_panel(ev.chat_id)

    if cmd == "/btn_style":
        s = arg.lower().strip()
        if s not in VALID_STYLES:
            return await r(f"القيم المسموحة: {', '.join(sorted(VALID_STYLES))}")
        DATA.setdefault("channel_button", {})["style"] = s
        mark_dirty()
        return await r(f"تم تغيير لون الزر إلى: <b>{s}</b>")

    if cmd == "/btn_text":
        if not arg:
            return await r("اكتب: <code>/btn_text اسم الزر</code>")
        DATA.setdefault("channel_button", {})["text"] = strip_emoji(arg)[:64]
        mark_dirty()
        return await r("تم تحديث نص الزر")

    if cmd == "/btn_url":
        if not arg:
            return await r("اكتب: <code>/btn_url @YourChannel</code> أو رابطاً كاملاً")
        url = arg.strip()
        if re.fullmatch(r"@?[A-Za-z0-9_]{4,}", url):
            url = "https://t.me/" + url.lstrip("@")
        DATA.setdefault("channel_button", {})["url"] = url
        mark_dirty()
        return await r(f"تم تحديث رابط الزر إلى: <code>{pyhtml.escape(url)}</code>")

    if cmd == "/btn_on":
        DATA.setdefault("channel_button", {})["enabled"] = True
        mark_dirty()
        return await r("زر القناة مفعّل")
    if cmd == "/btn_off":
        DATA.setdefault("channel_button", {})["enabled"] = False
        mark_dirty()
        return await r("زر القناة متوقف")

    if cmd == "/test":
        try:
            await send_text("<p>رسالة تجريبية</p>\n\n" + strip_emoji(DATA["signature"]),
                            reply_markup=build_channel_button_inline())
            return await r("نُشرت الرسالة التجريبية")
        except Exception as e:
            return await r(f"فشل: {pyhtml.escape(str(e))}")


# ============================================================
# معالج ضغطات الأزرار في لوحة الأدمن (callback)
# ============================================================
async def callback_handler(ev):
    data = ev.data.decode("utf-8", errors="ignore") if ev.data else ""
    if not data.startswith("chbtn:"):
        return await ev.answer()

    action = data.split(":", 1)[1]
    cfg = DATA.setdefault("channel_button", {})

    if action.startswith("style:"):
        s = action.split(":", 1)[1]
        if s in VALID_STYLES:
            cfg["style"] = s
            mark_dirty()
            await ev.answer(f"تم اختيار اللون: {s}")
            return await send_admin_panel(ev.chat_id, ev.message_id)
        return await ev.answer("لون غير صالح")

    if action == "toggle":
        cfg["enabled"] = not cfg.get("enabled", True)
        mark_dirty()
        await ev.answer("مفعّل" if cfg["enabled"] else "متوقف")
        return await send_admin_panel(ev.chat_id, ev.message_id)

    if action == "edit_text":
        PENDING_EDIT[ev.sender_id] = "text"
        return await ev.answer("أرسل الآن نص الزر الجديد", alert=True)

    if action == "edit_url":
        PENDING_EDIT[ev.sender_id] = "url"
        return await ev.answer("أرسل الآن الرابط الجديد", alert=True)

    if action == "preview":
        await ev.answer("جارٍ إرسال المعاينة...")
        try:
            await send_text("<p>هذه معاينة لزر القناة أدناه</p>",
                            reply_markup=build_channel_button_inline())
        except Exception as e:
            log.warning(f"preview: {e}")
        return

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
            log.info("بوت التحكم يعمل (أزرار + Rich API + لوحة زر القناة)")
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
