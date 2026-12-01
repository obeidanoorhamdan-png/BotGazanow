# -*- coding: utf-8 -*-
"""
بوت نشر الأخبار الاحترافي - الإصدار 11
=========================================
المتطلبات:   pip install "telethon>=1.37" aiohttp cryptg
المتغيرات:   API_ID, API_HASH, SESSION_STRING, TARGET_CHANNEL, BOT_TOKEN, ADMIN_IDS
اختيارية:    GIST_ID, GITHUB_TOKEN, PORT, TZ_NAME, POLL_SECONDS, MAX_AGE_MIN, MAX_MEDIA_MB

أهم ما تغيّر عن 10.1:
  • النشر عبر البوت (مع زر المصدر الحقيقي) وعند أي فشل ينتقل تلقائياً لحسابك الشخصي.
  • إصلاح خطأ الأزرار في Telethon (حساب المستخدم لا يستطيع إرسال أزرار) → رابط نصي بدلاً منها.
  • لا ضياع للأخبار: لا يُعلَّم الخبر "مشاهَداً" إلا بعد نجاح النشر (مع 3 محاولات).
  • تقسيم الرسائل الطويلة بأمان (بدون قص وسوم HTML) والتعامل مع حد الكابشن 1024.
  • حفظ الوسائط بخصائصها (فيديو/صوت/GIF) عند النشر عبر البوت.
  • الاستبدال والتمييز يعملان على النص فقط (لا يكسران الروابط).
  • منع التكرار يُحفظ بعد إعادة التشغيل، ولا يتأثر بالوقت أو البادئة.
  • لوحة تحكم بأزرار Inline (تعديل في نفس الرسالة) + شاشة تشخيص + اختبار نشر.
"""

import os
import re
import sys
import json
import time
import copy
import html as pyhtml
import hashlib
import asyncio
import logging
import tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta

import aiohttp
from aiohttp import web
from telethon import TelegramClient, events, utils, errors, functions, types, Button
from telethon.sessions import StringSession
from telethon.extensions import html as tl_html
from telethon.helpers import add_surrogate, del_surrogate

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

# ============================================================
# الإعدادات
# ============================================================
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()
TARGET = os.getenv("TARGET_CHANNEL", "Journalist_Gazan").strip().lstrip("@")
TARGET_IDENT = int(TARGET) if re.fullmatch(r"-?\d+", TARGET) else TARGET
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(x) for x in os.getenv("ADMIN_IDS", os.getenv("ADMIN_ID", "")).split(",")
    if x.strip().isdigit() and int(x) > 0
}
GIST_ID = os.getenv("GIST_ID", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "10000"))
TZ_NAME = os.getenv("TZ_NAME", "Asia/Gaza")

POLL_SECONDS = int(os.getenv("POLL_SECONDS", "20"))
POLL_MIN_AGE = int(os.getenv("POLL_MIN_AGE", "8"))       # يترك المجال للأحداث الفورية وللألبومات
MAX_AGE_MIN = int(os.getenv("MAX_AGE_MIN", "360"))       # لا ينشر أخباراً أقدم من هذا
POST_DELAY = float(os.getenv("POST_DELAY", "1.5"))       # فاصل بين المنشورات لتفادي FloodWait
MAX_RETRIES = 3
MAX_MEDIA_BYTES = int(os.getenv("MAX_MEDIA_MB", "200")) * 1024 * 1024
DEDUP_TTL = 6 * 3600
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096

DATA_FILE = Path("data.json")
DEFAULT_IMG = Path("default_image.jpg")
TMP_DIR = Path(tempfile.gettempdir()) / "newsbot"
TMP_DIR.mkdir(parents=True, exist_ok=True)

try:
    TZ = ZoneInfo(TZ_NAME) if ZoneInfo else timezone(timedelta(hours=3))
except Exception:
    TZ = timezone(timedelta(hours=3))

logging.basicConfig(
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    level=logging.INFO,
    handlers=[logging.StreamHandler()],
)
logging.getLogger("telethon").setLevel(logging.WARNING)
log = logging.getLogger("NewsBot")


def esc(s) -> str:
    return pyhtml.escape(str(s), quote=False)


# ============================================================
# البيانات
# ============================================================
DEFAULT = {
    "sources": {},
    "baseline": {},
    "seen": {},
    "recent": {},
    "blacklist": [],
    "replacements": [],
    "keywords_color": [],
    "enabled": True,
    "dedup": True,
    "template": "classic",
    "publish_mode": "auto",          # auto | bot | user
    "prefix": "",
    "suffix": "",
    "time_format": "",
    "hide_source_links": True,
    "convert_mentions": True,
    "strip_emoji": True,
    "translate": {"enabled": False, "to": "ar"},
    "filters": {
        "lang": {"enabled": False, "allowed": ["ar", "en"]},
        "media": {"enabled": False, "mode": "with"},
        "time": {"enabled": False, "start": "00:00", "end": "23:59"},
    },
    "notifications": {"on_post": False, "on_error": True, "on_blocked": True, "on_conn_lost": True},
    "broadcast": {"extra_channels": [], "fallback_channel": ""},
    "source_button": {"enabled": True, "text": "المصدر", "url": f"https://t.me/{TARGET}"},
    "stats": {"posted": 0, "skipped": 0, "errors": 0, "per_source": {}, "history": [],
              "since": datetime.now().isoformat()},
}

DATA: dict = {}
DIRTY = False
LOCK: asyncio.Lock = None
client: TelegramClient = None
bot: TelegramClient = None
TARGET_ENT = None
PREMIUM = False
PENDING: dict = {}
RETRY: dict = {}
ENTS: dict = {}
RT = {"user_can_post": False, "bot_can_post": False, "last_poll": 0.0, "last_error": "",
      "me": "", "target_title": "", "started": time.time()}


def mark_dirty():
    global DIRTY
    DIRTY = True


def deep_merge(dst: dict, src: dict):
    for k, v in src.items():
        if k in dst and isinstance(dst[k], dict) and isinstance(v, dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = v


def dget(path: str):
    d = DATA
    for p in path.split("."):
        d = d.get(p) if isinstance(d, dict) else None
    return d


def dset(path: str, val):
    parts = path.split(".")
    d = DATA
    for p in parts[:-1]:
        d = d.setdefault(p, {})
    d[parts[-1]] = val
    mark_dirty()


def pstat(key: str) -> dict:
    return DATA["stats"]["per_source"].setdefault(key, {"posted": 0, "skipped": 0, "errors": 0})


def load_local() -> dict:
    d = json.loads(json.dumps(DEFAULT))
    if DATA_FILE.exists():
        try:
            deep_merge(d, json.loads(DATA_FILE.read_text(encoding="utf-8")))
        except Exception as e:
            log.error(f"قراءة data.json فشلت: {e}")
    return normalize_data(d)


def normalize_data(d: dict) -> dict:
    bl = []
    for item in d.get("blacklist", []):
        if isinstance(item, str):
            bl.append({"word": item, "replacement": ""})
        elif isinstance(item, dict) and item.get("word"):
            bl.append({"word": item["word"], "replacement": item.get("replacement", "")})
    d["blacklist"] = bl
    for v in d.get("sources", {}).values():
        v.setdefault("enabled", True)
    if d.get("template") not in TEMPLATES:
        d["template"] = "classic"
    return d


async def gist_load():
    if not (GIST_ID and GITHUB_TOKEN):
        return None
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(f"https://api.github.com/gists/{GIST_ID}",
                             headers={"Authorization": f"token {GITHUB_TOKEN}"},
                             timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status == 200:
                    f = (await r.json()).get("files", {}).get("data.json")
                    if f:
                        return json.loads(f["content"])
                else:
                    log.error(f"Gist load status {r.status}")
    except Exception as e:
        log.error(f"Gist load: {e}")
    return None


async def gist_save(d):
    if not (GIST_ID and GITHUB_TOKEN):
        return
    try:
        async with aiohttp.ClientSession() as s:
            async with s.patch(f"https://api.github.com/gists/{GIST_ID}",
                               headers={"Authorization": f"token {GITHUB_TOKEN}",
                                        "Accept": "application/vnd.github.v3+json"},
                               json={"files": {"data.json": {"content": json.dumps(d, ensure_ascii=False)}}},
                               timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    log.error(f"Gist save status {r.status}")
    except Exception as e:
        log.error(f"Gist save: {e}")


async def flush():
    global DIRTY
    DIRTY = False
    try:
        DATA_FILE.write_text(json.dumps(DATA, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        log.error(f"حفظ محلي: {e}")
    await gist_save(DATA)


async def saver_loop():
    while True:
        await asyncio.sleep(10)
        if DIRTY:
            await flush()


# ============================================================
# تنظيف النص
# ============================================================
TG_HREF = re.compile(r"(?:t\.me|telegram\.me|telegram\.dog|^tg://)", re.I)
ANCHOR = re.compile(r'<a\s+href="([^"]*)"[^>]*>(.*?)</a>', re.S | re.I)
URL = re.compile(r'(?:https?://|tg://|www\.|(?:t|telegram)\.me/)[^\s<>"]+', re.I)
MENTION = re.compile(r"(?<![\w/@.])@[A-Za-z][A-Za-z0-9_]{3,31}")
PROMO = re.compile(
    r"(اشترك|إشترك|اشتراك|تابعنا|تابعونا|انضم|انضموا|للانضمام|قناتنا|رابط|للمزيد|"
    r"المصدر|مصدر|للتواصل|للاعلان|للإعلان|join|subscribe|follow|source|via)", re.I)
MARK = "\x00"

TAG_ALIAS = [
    (re.compile(r"<strong\b([^>]*)>", re.I), r"<b\1>"), (re.compile(r"</strong>", re.I), "</b>"),
    (re.compile(r"<em\b([^>]*)>", re.I), r"<i\1>"), (re.compile(r"</em>", re.I), "</i>"),
    (re.compile(r"<ins\b([^>]*)>", re.I), r"<u\1>"), (re.compile(r"</ins>", re.I), "</u>"),
    (re.compile(r"<strike\b([^>]*)>", re.I), r"<s\1>"), (re.compile(r"</strike>", re.I), "</s>"),
    (re.compile(r"<del\b([^>]*)>", re.I), r"<s\1>"), (re.compile(r"</del>", re.I), "</s>"),
]

EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u2190-\u21FF\u2900-\u297F"
    "\u00A9\u00AE\u203C\u2049\u2122\u2139\u3030\u303D\u3297\u3299\uFE0F\u200D\u20E3"
    "\U0001F1E6-\U0001F1FF\U000E0020-\U000E007F]+", flags=re.UNICODE)


def normalize_tags(h: str) -> str:
    for pat, repl in TAG_ALIAS:
        h = pat.sub(repl, h)
    return h


def strip_emoji(text: str) -> str:
    if not text:
        return text
    c = EMOJI_RE.sub("", text)
    c = re.sub(r"[ \t]{2,}", " ", c)
    c = re.sub(r"\n{3,}", "\n\n", c)
    return c.strip()


def remove_mentions(text: str) -> str:
    out = MENTION.sub("", text)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def convert_mentions_to_links(text: str) -> str:
    return re.sub(r"(?<![\w/@.])@([A-Za-z][A-Za-z0-9_]{3,31})",
                  lambda m: f'<a href="https://t.me/{m.group(1)}">{m.group(0)}</a>', text)


def clean_html(h: str) -> str:
    """يحذف روابط تيليجرام/الروابط العامة وأسطر الدعاية (القصيرة فقط) دون المساس بنص الخبر."""
    def anchor_sub(m):
        return MARK if TG_HREF.search(m.group(1)) else m.group(2)

    h = ANCHOR.sub(anchor_sub, h)
    h = URL.sub(MARK, h)
    out = []
    for line in h.split("\n"):
        visible = re.sub(r"<[^>]+>", "", line)
        has_mark = MARK in line
        if not has_mark and MENTION.search(visible) and PROMO.search(visible):
            line = MENTION.sub(MARK, line)
            has_mark = True
        if has_mark:
            stripped = line.replace(MARK, "")
            visible = re.sub(r"<[^>]+>", "", stripped)
            letters = re.sub(r"[\W_]+", "", visible)
            if len(letters) < 3 or (PROMO.search(visible) and len(letters) < 45):
                continue
            stripped = re.sub(r"(?:[\s|\-–—:•·]|&nbsp;)+((?:</[^>]+>)*)$", r"\1", stripped)
            line = stripped.strip()
        out.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def map_text_nodes(h: str, fn) -> str:
    """يطبّق fn على النص فقط ويترك الوسوم وخصائصها كما هي."""
    parts = re.split(r"(<[^>]+>)", h)
    return "".join(p if (p.startswith("<") and p.endswith(">")) else fn(p) for p in parts)


def balanced(s: str) -> bool:
    return len(re.findall(r"<(?!/)[a-zA-Z]", s)) == len(re.findall(r"</", s))


def norm_hash(plain: str):
    t = re.sub(r"[\W_]+", "", plain)[:250]
    return hashlib.md5(t.encode("utf-8")).hexdigest() if len(t) >= 15 else None


def detect_lang(text: str) -> str:
    ar = len(re.findall(r"[\u0600-\u06FF]", text))
    la = len(re.findall(r"[A-Za-z]", text))
    return "en" if la > ar else "ar"


def apply_replacements(h: str) -> str:
    for it in DATA.get("replacements", []):
        frm = it.get("from")
        if frm:
            pat = re.compile(re.escape(esc(frm)), re.I)
            to = esc(it.get("to", ""))
            h = map_text_nodes(h, lambda t, p=pat, r=to: p.sub(lambda _m: r, t))
    return h


def apply_keywords(h: str) -> str:
    for it in DATA.get("keywords_color", []):
        w = it.get("word")
        if w:
            pat = re.compile(rf"(?<!\w){re.escape(esc(w))}(?!\w)", re.I)
            h = map_text_nodes(h, lambda t, p=pat: p.sub(lambda m: f"<b>{m.group(0)}</b>", t))
    return h


TEMPLATES = {
    "classic": "عنوان عريض ثم النص",
    "headline": "عنوان عريض + النص داخل اقتباس",
    "modern": "كل الخبر داخل اقتباس",
    "minimal": "بدون تنسيق إضافي",
}


def apply_template(h: str) -> str:
    tpl = DATA.get("template", "classic")
    if tpl == "minimal" or not h:
        return h
    if tpl == "modern":
        return f"<blockquote>{h}</blockquote>"
    first, _, rest = h.partition("\n")
    rest = rest.strip()
    plain_first = re.sub(r"<[^>]+>", "", first)
    if rest and len(plain_first) <= 120 and balanced(first) and balanced(rest):
        if tpl == "headline":
            return f"<b>{first}</b>\n<blockquote>{rest}</blockquote>"
        return f"<b>{first}</b>\n\n{rest}"
    return h


def add_decorations(h: str, dt) -> str:
    fmt = DATA.get("time_format") or ""
    if fmt and dt:
        try:
            h = f"{h}\n\n{esc(dt.astimezone(TZ).strftime(fmt))}"
        except Exception:
            pass
    pre, suf = DATA.get("prefix") or "", DATA.get("suffix") or ""
    if pre:
        h = f"{pre}\n{h}"
    if suf:
        h = f"{h}\n{suf}"
    return h


async def translate_text(text: str, to: str = "ar") -> str:
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get("https://translate.googleapis.com/translate_a/single",
                             params={"client": "gtx", "sl": "auto", "tl": to, "dt": "t", "q": text[:4500]},
                             timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status == 200:
                    data = await r.json()
                    return "".join(seg[0] for seg in data[0] if seg[0])
    except Exception as e:
        log.warning(f"ترجمة: {e}")
    return text


async def build_html(m):
    """يرجع (html_النهائي, نص_أساسي_للمقارنة)."""
    h = normalize_tags(tl_html.unparse(m.raw_text, m.entities or []))
    if DATA.get("hide_source_links", True):
        h = clean_html(h)
    h = re.sub(r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>", r"\1", h, flags=re.S | re.I)
    if DATA.get("strip_emoji", True):
        h = strip_emoji(h)
    h = convert_mentions_to_links(h) if DATA.get("convert_mentions", True) else remove_mentions(h)
    h = apply_keywords(apply_replacements(h))
    tr = DATA["translate"]
    if tr.get("enabled"):
        plain = tl_html.parse(h)[0]
        if plain and detect_lang(plain) != tr.get("to", "ar"):
            h = esc(await translate_text(plain, tr.get("to", "ar")))
    h = h.strip()
    core = tl_html.parse(h)[0] if h else ""
    h = add_decorations(apply_template(h), m.date)
    return h.strip(), core


# ============================================================
# الفلاتر
# ============================================================
def match_blacklist(raw: str):
    low = (raw or "").lower()
    for it in DATA.get("blacklist", []):
        w = (it.get("word") or "").lower()
        if w and w in low:
            return it
    return None


def passes_time_filter() -> bool:
    f = DATA["filters"]["time"]
    if not f.get("enabled"):
        return True
    now = datetime.now(TZ).strftime("%H:%M")
    s, e = f.get("start", "00:00"), f.get("end", "23:59")
    return (s <= now <= e) if s <= e else (now >= s or now <= e)


def passes_lang_filter(text: str) -> bool:
    f = DATA["filters"]["lang"]
    return True if not f.get("enabled") else detect_lang(text) in f.get("allowed", ["ar", "en"])


def passes_media_filter(has_media: bool) -> bool:
    f = DATA["filters"]["media"]
    if not f.get("enabled"):
        return True
    return has_media if f.get("mode") == "with" else (not has_media)


# ============================================================
# منع التكرار (محفوظ بعد إعادة التشغيل)
# ============================================================
def sig_of(core: str, media_msgs):
    h = norm_hash(core)
    if h:
        return h
    if media_msgs:
        ids = [str(getattr(m.photo or m.document, "id", "")) for m in media_msgs]
        return hashlib.md5("|".join(ids).encode()).hexdigest()
    return None


def is_recent(sig: str) -> bool:
    ts = DATA["recent"].get(sig)
    return bool(ts and time.time() - ts < DEDUP_TTL)


def remember(sig: str):
    r = DATA["recent"]
    r[sig] = time.time()
    now = time.time()
    for k in [k for k, t in r.items() if now - t > DEDUP_TTL]:
        r.pop(k, None)
    if len(r) > 600:
        for k, _ in sorted(r.items(), key=lambda kv: kv[1])[:100]:
            r.pop(k, None)


# ============================================================
# الإرسال
# ============================================================
def build_button():
    cfg = DATA.get("source_button", {})
    if not cfg.get("enabled", True):
        return None
    return [[Button.url(cfg.get("text") or "المصدر", cfg.get("url") or f"https://t.me/{TARGET}")]]


def source_link_html():
    cfg = DATA.get("source_button", {})
    if not cfg.get("enabled", True):
        return ""
    url = pyhtml.escape(cfg.get("url") or f"https://t.me/{TARGET}", quote=True)
    return f'<a href="{url}">{esc(cfg.get("text") or "المصدر")}</a>'


def split_message(text: str, ents, limit: int = TEXT_LIMIT):
    """يقسّم النص مع كياناته (بدون كسر التنسيق)."""
    s = add_surrogate(text)
    if len(s) <= limit:
        return [(text, ents)]
    chunks, pos = [], 0
    while pos < len(s):
        end = min(pos + limit, len(s))
        if end < len(s):
            cut = s.rfind("\n", pos + limit // 2, end)
            if cut == -1:
                cut = s.rfind(" ", pos + limit // 2, end)
            if cut != -1:
                end = cut + 1
            if 0xDC00 <= ord(s[end]) <= 0xDFFF:
                end -= 1
        pe = []
        for e in ents:
            a, b = max(e.offset, pos), min(e.offset + e.length, end)
            if b > a:
                n = copy.copy(e)
                n.offset, n.length = a - pos, b - a
                pe.append(n)
        chunks.append((del_surrogate(s[pos:end]), pe))
        pos = end
    return chunks


async def get_ent(cl, ident):
    k = (id(cl), str(ident))
    if k not in ENTS:
        ENTS[k] = await cl.get_entity(ident)
    return ENTS[k]


async def prepare_media(cl, items, upload: bool):
    """يجهّز الوسائط. upload=True: تنزيل ثم رفع بخصائص الملف الأصلية (مطلوب للبوت)."""
    files, tmp = [], []
    for it in items:
        if isinstance(it, str):
            files.append(it)
        elif not upload:
            files.append(it.media)
        else:
            path = await client.download_media(it, file=str(TMP_DIR) + os.sep)
            if not path:
                continue
            tmp.append(path)
            up = await cl.upload_file(path)
            if isinstance(it.media, types.MessageMediaPhoto):
                files.append(types.InputMediaUploadedPhoto(file=up))
            else:
                d = it.document
                files.append(types.InputMediaUploadedDocument(
                    file=up, mime_type=d.mime_type or "application/octet-stream",
                    attributes=list(d.attributes or [])))
    return files, tmp


async def _send(cl, ent, html_text: str, items, as_bot: bool):
    n = len(items)
    use_btn = as_bot and n <= 1
    body = html_text
    if not use_btn:
        link = source_link_html()
        if link:
            body = f"{body}\n\n{link}" if body else link
    kb = build_button() if use_btn else None
    plain, ents = tl_html.parse(body) if body else ("", [])
    sent = []

    async def send_text():
        chunks = split_message(plain, ents)
        for i, (t, e) in enumerate(chunks):
            sent.append(await cl.send_message(ent, t, formatting_entities=e, link_preview=False,
                                              buttons=kb if i == len(chunks) - 1 else None))

    if not items:
        await send_text()
        return sent

    async def send_media(upload: bool):
        files, tmp = await prepare_media(cl, items, upload)
        try:
            if not files:
                return False
            cap_ok = len(add_surrogate(plain)) <= CAPTION_LIMIT
            caption = body if cap_ok else ""
            if len(files) == 1:
                sent.append(await cl.send_file(ent, files[0], caption=caption, parse_mode="html",
                                               buttons=kb if cap_ok else None))
            else:
                res = await cl.send_file(ent, files, caption=[caption] + [""] * (len(files) - 1),
                                         parse_mode="html")
                sent.extend(res if isinstance(res, list) else [res])
            if not cap_ok:
                await send_text()
            return True
        finally:
            for p in tmp:
                try:
                    os.remove(p)
                except Exception:
                    pass

    if as_bot:
        await send_media(upload=True)
    else:
        try:
            await send_media(upload=False)
        except Exception as e:
            log.warning(f"إرسال بالمرجع فشل ({type(e).__name__}) → تنزيل ثم رفع")
            sent.clear()
            await send_media(upload=True)
    return sent


def publish_order(allow_bot: bool = True):
    pm = DATA.get("publish_mode", "auto")
    order = []
    if pm in ("auto", "bot") and allow_bot and bot and RT["bot_can_post"]:
        order.append("bot")
    order.append("user")
    return order


async def deliver(ident, html_text: str, items, allow_bot: bool = True):
    """ينشر في قناة واحدة. يرجع (mode, client, entity, sent)."""
    last = None
    for mode in publish_order(allow_bot):
        cl = bot if mode == "bot" else client
        try:
            ent = await get_ent(cl, ident)
            sent = await _send(cl, ent, html_text, items, as_bot=(mode == "bot"))
            return mode, cl, ent, sent
        except Exception as e:
            last = e
            ENTS.pop((id(cl), str(ident)), None)
            RT["last_error"] = f"{mode}: {type(e).__name__}: {e}"
            log.warning(f"النشر عبر {mode} فشل: {type(e).__name__}: {e}")
            if mode == "bot" and isinstance(e, (errors.ChatAdminRequiredError, errors.ChatWriteForbiddenError,
                                                errors.ChannelPrivateError, errors.UserNotParticipantError)):
                RT["bot_can_post"] = False
    raise last or RuntimeError("لا توجد طريقة نشر متاحة")


async def notify(kind: str, text: str):
    if not DATA.get("notifications", {}).get(f"on_{kind}") or not bot or not ADMIN_IDS:
        return
    for admin in ADMIN_IDS:
        try:
            await bot.send_message(admin, text, parse_mode="html")
        except Exception:
            pass


# ============================================================
# منطق النشر
# ============================================================
def is_media(m) -> bool:
    return isinstance(m.media, (types.MessageMediaPhoto, types.MessageMediaDocument))


def skip(key: str, why: str):
    DATA["stats"]["skipped"] += 1
    pstat(key)["skipped"] += 1
    log.info(f"⏭ تخطي ({why}) من {key}")


async def publish(key, msgs):
    title = DATA["sources"].get(key, {}).get("title", key)
    if not passes_time_filter():
        return skip(key, "فلتر الوقت")

    text_msg = next((m for m in msgs if m.raw_text), None)
    raw = text_msg.raw_text if text_msg else ""

    hit = match_blacklist(raw)
    if hit:
        skip(key, "كلمة محظورة")
        await notify("blocked", f"⛔ خبر محظور من <b>{esc(title)}</b>\nبسبب: <code>{esc(hit['word'])}</code>")
        repl = (hit.get("replacement") or "").strip()
        if repl:
            await deliver(TARGET_IDENT, repl, [])
        return

    if not passes_lang_filter(raw):
        return skip(key, "فلتر اللغة")

    media_msgs = [m for m in msgs if is_media(m)]
    if not passes_media_filter(bool(media_msgs)):
        return skip(key, "فلتر الوسائط")

    html_text, core = ("", "")
    if text_msg:
        html_text, core = await build_html(text_msg)
    if not html_text and not media_msgs:
        return skip(key, "نص فارغ بعد التنظيف")

    sig = sig_of(core, media_msgs)
    if DATA["dedup"] and sig and is_recent(sig):
        return skip(key, "مكرر")

    items = list(media_msgs)
    if not items and html_text and DEFAULT_IMG.exists():
        items = [str(DEFAULT_IMG)]
    allow_bot = all((getattr(m.file, "size", 0) or 0) <= MAX_MEDIA_BYTES for m in media_msgs)

    bc = DATA["broadcast"]
    try:
        await deliver(TARGET_IDENT, html_text, items, allow_bot)
    except Exception as e:
        fb = bc.get("fallback_channel")
        if not fb:
            raise
        await deliver(fb, html_text, items, allow_bot)
        await notify("error", f"⚠ فشل النشر بالقناة الأساسية فنُشر في الاحتياطية\n<code>{esc(str(e)[:150])}</code>")

    for ch in bc.get("extra_channels", []):
        try:
            await asyncio.sleep(1)
            await deliver(ch, html_text, items, allow_bot)
        except Exception as e:
            DATA["stats"]["errors"] += 1
            log.warning(f"نشر إلى {ch}: {e}")

    if sig:
        remember(sig)
    st = DATA["stats"]
    st["posted"] += 1
    pstat(key)["posted"] += 1
    st["history"].append({"ts": datetime.now(TZ).isoformat(), "source": title, "preview": (core or "[وسائط]")[:80]})
    st["history"] = st["history"][-100:]
    log.info(f"✅ نُشر من: {title}")
    await notify("post", f"✅ نُشر من: <b>{esc(title)}</b>")
    await asyncio.sleep(POST_DELAY)


async def handle_group(chat_id, msgs, force: bool = False):
    key = str(chat_id)
    src = DATA["sources"].get(key)
    if not DATA["enabled"] or not src or not src.get("enabled", True):
        return
    msgs = sorted((m for m in msgs if not m.action), key=lambda m: m.id)
    if not msgs:
        return
    async with LOCK:
        seen = DATA["seen"].setdefault(key, [])
        new = msgs if force else [m for m in msgs if m.id not in seen]
        if not new:
            return
        rid = f"{key}:{new[0].id}"
        done = True
        try:
            await publish(key, new)
            src.pop("last_error", None)
            RETRY.pop(rid, None)
        except Exception as e:
            DATA["stats"]["errors"] += 1
            pstat(key)["errors"] += 1
            RT["last_error"] = f"{type(e).__name__}: {e}"
            src["last_error"] = str(e)[:100]
            RETRY[rid] = RETRY.get(rid, 0) + 1
            done = force or RETRY[rid] >= MAX_RETRIES
            log.error(f"فشل النشر (محاولة {RETRY[rid]}/{MAX_RETRIES}): {e}", exc_info=True)
            await notify("error", f"❌ فشل النشر من <b>{esc(src.get('title', key))}</b> "
                                  f"(محاولة {RETRY[rid]}/{MAX_RETRIES})\n<code>{esc(str(e)[:200])}</code>")
            if done:
                RETRY.pop(rid, None)
        if done:
            for m in new:
                if m.id not in seen:
                    seen.append(m.id)
            del seen[:-300]
        mark_dirty()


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
                    last_conn = False
                    await notify("conn_lost", "⚠️ انقطع الاتصال — إعادة المحاولة...")
                await client.connect()
                continue
            if not last_conn:
                last_conn = True
                log.info("✅ استُعيد الاتصال")
            RT["last_poll"] = time.time()
            now = datetime.now(timezone.utc)
            for key, src in list(DATA["sources"].items()):
                if not src.get("enabled", True):
                    continue
                try:
                    msgs = await client.get_messages(int(key), limit=20)
                except errors.FloodWaitError as e:
                    await asyncio.sleep(e.seconds + 1)
                    continue
                except Exception as e:
                    src["last_error"] = f"فحص: {str(e)[:80]}"
                    log.warning(f"poll {key}: {e}")
                    continue
                base = DATA["baseline"].get(key, 0)
                seen = set(DATA["seen"].get(key, []))
                fresh = [m for m in msgs
                         if m.id > base and m.id not in seen and not m.action
                         and timedelta(seconds=POLL_MIN_AGE) < (now - m.date) < timedelta(minutes=MAX_AGE_MIN)]
                groups = {}
                for m in fresh:
                    groups.setdefault(m.grouped_id or f"s{m.id}", []).append(m)
                if groups:
                    log.info(f"🔍 poll {src.get('title', key)}: {len(groups)} خبر جديد")
                for g in sorted(groups.values(), key=lambda g: g[0].id):
                    await handle_group(int(key), g)
                await asyncio.sleep(0.3)
        except Exception as e:
            log.error(f"poller: {e}", exc_info=True)


async def refresh_perms():
    try:
        p = await client.get_permissions(TARGET_ENT)
        RT["user_can_post"] = bool(getattr(TARGET_ENT, "megagroup", False) or p.is_creator
                                   or (p.is_admin and getattr(p, "post_messages", False)))
    except Exception as e:
        RT["user_can_post"] = False
        RT["last_error"] = f"فحص صلاحية الحساب: {e}"
    if bot:
        try:
            ent = await get_ent(bot, TARGET_IDENT)
            p = await bot.get_permissions(ent, await bot.get_me())
            RT["bot_can_post"] = bool(getattr(ent, "megagroup", False) or p.is_creator
                                      or (p.is_admin and getattr(p, "post_messages", False)))
        except Exception as e:
            RT["bot_can_post"] = False
            log.info(f"البوت ليس مشرفاً في القناة أو تعذّر الفحص: {e}")


async def watchdog():
    prev = None
    while True:
        await asyncio.sleep(600)
        try:
            await refresh_perms()
            ok = RT["user_can_post"] or RT["bot_can_post"]
            if prev is not False and not ok:
                await notify("error", f"🚨 لا توجد صلاحية نشر في @{esc(TARGET)} — أضف الحساب أو البوت كمشرف.")
            prev = ok
        except Exception:
            pass


# ============================================================
# المصادر
# ============================================================
async def resolve_and_join(token: str):
    token = token.strip().strip(",;")
    m = re.match(r"(?:https?://)?(?:t|telegram)\.me/(?:joinchat/|\+)([\w-]+)", token)
    if m:
        h = m.group(1)
        chk = await client(functions.messages.CheckChatInviteRequest(h))
        if isinstance(chk, types.ChatInviteAlready):
            return chk.chat
        return (await client(functions.messages.ImportChatInviteRequest(h))).chats[0]
    name = re.sub(r"^(?:https?://)?(?:t|telegram)\.me/", "", token).lstrip("@").split("/")[0].split("?")[0]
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
    key, title = str(pid), getattr(ent, "title", str(pid))
    if pid == utils.get_peer_id(TARGET_ENT):
        return "⛔ لا يمكن إضافة قناتك الخاصة كمصدر"
    if key in DATA["sources"]:
        return f"⚠️ موجودة مسبقاً: {esc(title)}"
    last = await client.get_messages(ent, limit=1)
    DATA["baseline"][key] = last[0].id if last else 0
    DATA["sources"][key] = {"title": title, "username": getattr(ent, "username", None), "enabled": True}
    mark_dirty()
    return f"✅ أُضيفت: <b>{esc(title)}</b>"


async def publish_latest_now() -> str:
    st = DATA["stats"]
    b = (st["posted"], st["skipped"], st["errors"])
    for key, src in list(DATA["sources"].items()):
        if not src.get("enabled", True):
            continue
        try:
            msgs = await client.get_messages(int(key), limit=6)
        except Exception as e:
            log.warning(f"now {key}: {e}")
            continue
        groups = {}
        for m in msgs:
            if not m.action:
                groups.setdefault(m.grouped_id or f"s{m.id}", []).append(m)
        if groups:
            await handle_group(int(key), max(groups.values(), key=lambda g: max(x.id for x in g)), force=True)
    a = (st["posted"], st["skipped"], st["errors"])
    return f"✅ نُشر: {a[0]-b[0]} • ⏭ تخطي: {a[1]-b[1]} • ❌ أخطاء: {a[2]-b[2]}"


async def test_publish() -> str:
    mode, cl, ent, sent = await deliver(TARGET_IDENT, "<b>🧪 اختبار النشر</b> — سيُحذف تلقائياً", [])

    async def _del():
        await asyncio.sleep(8)
        try:
            await cl.delete_messages(ent, sent)
        except Exception:
            pass
    asyncio.create_task(_del())
    return f"✅ نجح الاختبار عبر {'البوت' if mode == 'bot' else 'حسابك'} (سيُحذف بعد 8 ثوانٍ)"


# ============================================================
# لوحة التحكم (Inline)
# ============================================================
def B(text, data):
    return Button.inline(text, data.encode())


TOGGLES = {
    "dedup": ("dedup", "منع التكرار"),
    "strip": ("strip_emoji", "حذف الإيموجي"),
    "ment": ("convert_mentions", "المنشن كرابط"),
    "links": ("hide_source_links", "إخفاء روابط المصادر"),
    "btn": ("source_button.enabled", "زر المصدر"),
    "tr": ("translate.enabled", "الترجمة"),
    "fl": ("filters.lang.enabled", "فلتر اللغة"),
    "fm": ("filters.media.enabled", "فلتر الوسائط"),
    "ft": ("filters.time.enabled", "فلتر الوقت"),
    "n1": ("notifications.on_post", "عند كل نشر"),
    "n2": ("notifications.on_error", "عند خطأ"),
    "n3": ("notifications.on_blocked", "عند كلمة محظورة"),
    "n4": ("notifications.on_conn_lost", "عند انقطاع الاتصال"),
}


def tbtn(key, page):
    path, label = TOGGLES[key]
    return B(f"{'🟢' if dget(path) else '⚪'} {label}", f"x:{key}:{page}")


def ago(ts: float) -> str:
    if not ts:
        return "—"
    s = int(time.time() - ts)
    return f"{s} ث" if s < 60 else (f"{s // 60} د" if s < 3600 else f"{s // 3600} س")


def publish_label() -> str:
    pm = {"auto": "تلقائي", "bot": "بوت", "user": "حسابك"}[DATA.get("publish_mode", "auto")]
    cur = "البوت + زر المصدر" if publish_order()[0] == "bot" else "حسابك + رابط المصدر"
    return f"{pm} ← الآن: {cur}"


def page_main():
    s, srcs = DATA["stats"], DATA["sources"]
    on = sum(1 for v in srcs.values() if v.get("enabled", True))
    t = (f"<b>🏠 لوحة التحكم</b>\n\n"
         f"الحالة: {'🟢 يعمل' if DATA['enabled'] else '⏸ متوقف'}\n"
         f"القناة: @{esc(TARGET)}\n"
         f"المصادر: {on}/{len(srcs)} مفعّلة\n"
         f"طريقة النشر: {publish_label()}\n\n"
         f"✅ منشور: <b>{s['posted']}</b>   ⏭ متخطى: <b>{s['skipped']}</b>   ❌ أخطاء: <b>{s['errors']}</b>")
    return t, [
        [B("📡 المصادر", "p:src"), B("🚀 نشر آخر خبر", "a:now")],
        [B("⏸ إيقاف" if DATA["enabled"] else "▶ تشغيل", "a:power"), B("📜 السجل", "p:hist")],
        [B("🎨 القالب", "p:tpl"), B("🧹 المحتوى", "p:cnt")],
        [B("🔍 الفلاتر", "p:flt"), B("🔔 الإشعارات", "p:ntf")],
        [B("⚙ الإعدادات", "p:set"), B("🩺 التشخيص", "p:diag")],
    ]


def page_src():
    rows, lines = [], []
    for i, (k, v) in enumerate(DATA["sources"].items()):
        en = v.get("enabled", True)
        ps = DATA["stats"]["per_source"].get(k, {})
        line = f"{i + 1}. {'✅' if en else '⏸'} <b>{esc(v['title'])}</b> — {ps.get('posted', 0)} منشور"
        if v.get("last_error"):
            line += f"\n     ⚠ {esc(v['last_error'][:60])}"
        lines.append(line)
        rows.append([B(f"{'⏸ إيقاف' if en else '▶ تفعيل'} {i + 1}", f"s:t:{i}"), B(f"🗑 حذف {i + 1}", f"s:d:{i}")])
    rows += [[B("➕ إضافة مصدر", "s:add")], [B("🔙 رجوع", "p:main")]]
    return "<b>📡 المصادر</b>\n\n" + ("\n".join(lines) or "لا توجد مصادر بعد."), rows


def page_tpl():
    cur = DATA.get("template")
    rows = [[B(f"{'✅' if k == cur else '▫'} {k} — {d}", f"t:{k}")] for k, d in TEMPLATES.items()]
    rows.append([B("🔙 رجوع", "p:main")])
    return "<b>🎨 قالب النشر</b>\n\nاختر شكل ظهور الخبر في القناة:", rows


CONTENT = {"bl": ("🚫 الكلمات المحظورة", "blacklist"), "rep": ("🔁 الاستبدالات", "replacements"),
           "kw": ("🔆 الكلمات المميزة (عريض)", "keywords_color")}


def item_label(kind, it):
    if kind == "bl":
        return it["word"] + (f" ← {it['replacement'][:20]}" if it.get("replacement") else "")
    return f"{it['from']} ← {it['to'] or '∅'}" if kind == "rep" else it["word"]


def page_cnt():
    rows = [[B(f"{t} ({len(DATA[f])})", f"c:list:{k}")] for k, (t, f) in CONTENT.items()]
    rows.append([B("🔙 رجوع", "p:main")])
    return "<b>🧹 إدارة المحتوى</b>\n\nالكلمات المحظورة تمنع نشر الخبر، والاستبدال يغيّر الكلمة، والتمييز يجعلها عريضة.", rows


def page_clist(kind):
    title, field = CONTENT[kind]
    items = DATA[field][:30]
    lines, rows = [f"<b>{title}</b>\n"], []
    for i, it in enumerate(items):
        lab = item_label(kind, it)
        lines.append(f"{i + 1}. {esc(lab)}")
        rows.append([B(f"🗑 {i + 1}. {lab[:24]}", f"c:del:{kind}:{i}")])
    if not items:
        lines.append("القائمة فارغة.")
    rows.append([B("➕ إضافة", f"c:add:{kind}"), B("🔙 رجوع", "p:cnt")])
    return "\n".join(lines), rows


def page_flt():
    f = DATA["filters"]
    al = f["lang"].get("allowed", [])
    return "<b>🔍 الفلاتر</b>", [
        [tbtn("fl", "flt")],
        [B(f"{'✅' if 'ar' in al else '⬜'} عربي", "f:lang:ar"), B(f"{'✅' if 'en' in al else '⬜'} إنجليزي", "f:lang:en")],
        [tbtn("fm", "flt")],
        [B("الوضع: " + ("مع وسائط فقط" if f["media"].get("mode") == "with" else "بدون وسائط فقط"), "f:media")],
        [tbtn("ft", "flt")],
        [B(f"🕒 {f['time']['start']} → {f['time']['end']} ({TZ_NAME})", "e:timerange")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_ntf():
    return "<b>🔔 الإشعارات</b>\n\nتصلك على الخاص من البوت.", \
        [[tbtn(k, "ntf")] for k in ("n1", "n2", "n3", "n4")] + [[B("🔙 رجوع", "p:main")]]


def page_set():
    d, sb = DATA, DATA["source_button"]
    t = (f"<b>⚙ الإعدادات</b>\n\n"
         f"البادئة: {esc(d['prefix'][:40]) or '—'}\nاللاحقة: {esc(d['suffix'][:40]) or '—'}\n"
         f"تنسيق الوقت: <code>{esc(d['time_format']) or '—'}</code>\n"
         f"زر المصدر: {esc(sb['text'])} → {esc(sb['url'])}\n"
         f"صورة افتراضية: {'✅' if DEFAULT_IMG.exists() else '—'}")
    return t, [
        [tbtn("dedup", "set"), tbtn("strip", "set")],
        [tbtn("ment", "set"), tbtn("links", "set")],
        [tbtn("btn", "set"), tbtn("tr", "set")],
        [B("✏ البادئة", "e:prefix"), B("✏ اللاحقة", "e:suffix")],
        [B("⏰ تنسيق الوقت", "e:timefmt"), B("🖼 صورة افتراضية", "e:img")],
        [B("🔗 اسم الزر", "e:btntext"), B("🔗 رابط الزر", "e:btnurl")],
        [B("📤 طريقة النشر", "a:mode"), B("📢 قنوات البث", "p:bc")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_bc():
    bc = DATA["broadcast"]
    t = (f"<b>📢 قنوات البث</b>\n\nإضافية: {esc(', '.join(bc['extra_channels'])) or '—'}\n"
         f"احتياطية: {esc(bc['fallback_channel']) or '—'}\n\nيجب أن يكون الحساب/البوت مشرفاً فيها.")
    return t, [[B("➕ قناة إضافية", "e:extra"), B("➕ قناة احتياطية", "e:fallback")],
               [B("🗑 مسح الكل", "a:clrbc"), B("🔙 رجوع", "p:set")]]


def page_hist():
    h = DATA["stats"].get("history", [])[-15:][::-1]
    lines = [f"{it['ts'][11:16]} • <b>{esc(it['source'])}</b>\n   {esc(it['preview'])}" for it in h]
    return "<b>📜 آخر المنشورات</b>\n\n" + ("\n".join(lines) or "لا يوجد سجل بعد."), [[B("🔙 رجوع", "p:main")]]


def page_diag():
    r = RT
    yn = lambda v: "✅" if v else "❌"
    lines = ["<b>🩺 التشخيص</b>\n",
             f"الحساب: {esc(r['me'])}{' ⭐' if PREMIUM else ''}",
             f"القناة: {esc(r['target_title'] or TARGET)}",
             f"صلاحية النشر (حسابك): {yn(r['user_can_post'])}",
             f"صلاحية النشر (البوت): {yn(r['bot_can_post']) if bot else '— غير مفعّل'}",
             f"طريقة النشر: {publish_label()}",
             f"آخر فحص للمصادر: منذ {ago(r['last_poll'])}",
             f"وقت التشغيل: {ago(r['started'])}",
             f"حفظ سحابي (Gist): {'✅' if GIST_ID and GITHUB_TOKEN else '❌ غير مفعّل — تضيع البيانات عند إعادة النشر'}"]
    if not (r["user_can_post"] or r["bot_can_post"]):
        lines.append("\n🚨 لا توجد صلاحية نشر! أضف الحساب أو البوت كمشرف مع صلاحية «نشر الرسائل».")
    elif bot and not r["bot_can_post"]:
        lines.append("\n💡 أضف البوت كمشرف في القناة ليظهر زر المصدر الحقيقي تحت الأخبار.")
    if r["last_error"]:
        lines.append(f"\nآخر خطأ:\n<code>{esc(r['last_error'][:250])}</code>")
    return "\n".join(lines), [[B("🔄 إعادة الفحص", "a:diag"), B("🧪 اختبار النشر", "a:test")],
                              [B("🔙 رجوع", "p:main")]]


PAGES = {"main": page_main, "src": page_src, "tpl": page_tpl, "cnt": page_cnt, "flt": page_flt,
         "ntf": page_ntf, "set": page_set, "bc": page_bc, "hist": page_hist, "diag": page_diag}


def render(page: str):
    return page_clist(page[3:]) if page.startswith("cl:") else PAGES.get(page, page_main)()


async def out(ev, text, btns):
    try:
        if isinstance(ev, events.CallbackQuery.Event):
            await ev.edit(text, buttons=btns, parse_mode="html", link_preview=False)
        else:
            await ev.respond(text, buttons=btns, parse_mode="html", link_preview=False)
    except errors.MessageNotModifiedError:
        pass
    except Exception as e:
        log.warning(f"عرض الصفحة: {e}")


async def show(ev, page="main", notice=""):
    text, btns = render(page)
    await out(ev, f"{notice}\n\n{text}" if notice else text, btns)


PROMPTS = {
    "add_source": "📡 أرسل يوزر القناة أو رابطها (أو رابط دعوة خاص).",
    "bl_word": "🚫 أرسل الكلمة أو العبارة المراد حظرها.",
    "bl_repl": "أرسل نصاً يُنشر بدل الخبر المحظور، أو أرسل <b>-</b> للمنع فقط دون نشر شيء.",
    "rep_from": "🔁 أرسل الكلمة الأصلية.",
    "rep_to": "أرسل الكلمة البديلة (أو <b>-</b> للحذف).",
    "kw_word": "🔆 أرسل الكلمة التي تريد تمييزها بخط عريض.",
    "set_prefix": "✏ أرسل البادئة (يدعم التنسيق) أو <b>-</b> للحذف.",
    "set_suffix": "✏ أرسل اللاحقة (يدعم التنسيق) أو <b>-</b> للحذف.",
    "set_time_format": "⏰ أرسل تنسيق الوقت مثل <code>%H:%M - %d/%m/%Y</code> أو <b>-</b> للإيقاف.",
    "btn_text": "🔗 أرسل اسم الزر.",
    "btn_url": "🔗 أرسل الرابط أو @يوزر.",
    "set_image": "🖼 أرسل صورة (تُنشر مع الأخبار النصية فقط) أو <b>-</b> للحذف.",
    "add_extra": "📢 أرسل @يوزر القناة الإضافية.",
    "set_fallback": "📢 أرسل @يوزر القناة الاحتياطية.",
    "time_range": "🕒 أرسل المدة بالشكل <code>08:00-23:00</code>",
}
EDIT_MAP = {"prefix": ("set_prefix", "set"), "suffix": ("set_suffix", "set"), "timefmt": ("set_time_format", "set"),
            "btntext": ("btn_text", "set"), "btnurl": ("btn_url", "set"), "img": ("set_image", "set"),
            "extra": ("add_extra", "bc"), "fallback": ("set_fallback", "bc"), "timerange": ("time_range", "flt")}


async def ask(ev, action, back, ctx=None):
    PENDING[ev.sender_id] = {"action": action, "back": back, "ctx": ctx or {}}
    await out(ev, PROMPTS[action], [[B("✖ إلغاء", "a:cancel")]])


def html_of(ev) -> str:
    return tl_html.unparse(ev.raw_text or "", ev.message.entities or []).strip()


async def handle_pending(ev, st, text):
    a, back, ctx = st["action"], st["back"], st["ctx"]
    dash = text.strip() == "-"
    if a == "add_source":
        try:
            msg = await add_source(await resolve_and_join(text))
        except Exception as e:
            msg = f"❌ {esc(str(e)[:120])}"
        return await show(ev, "src", msg)
    if a == "bl_word":
        return await ask(ev, "bl_repl", "cnt", {"word": text.strip()})
    if a == "bl_repl":
        DATA["blacklist"].append({"word": ctx["word"], "replacement": "" if dash else html_of(ev)})
        mark_dirty()
        return await show(ev, "cl:bl", "✅ تمت الإضافة")
    if a == "rep_from":
        return await ask(ev, "rep_to", "cnt", {"from": text.strip()})
    if a == "rep_to":
        DATA["replacements"].append({"from": ctx["from"], "to": "" if dash else text.strip()})
        mark_dirty()
        return await show(ev, "cl:rep", "✅ تمت الإضافة")
    if a == "kw_word":
        DATA["keywords_color"].append({"word": text.strip()})
        mark_dirty()
        return await show(ev, "cl:kw", "✅ تمت الإضافة")
    if a in ("set_prefix", "set_suffix"):
        dset("prefix" if a == "set_prefix" else "suffix", "" if dash else html_of(ev))
        return await show(ev, "set", "✅ تم")
    if a == "set_time_format":
        try:
            datetime.now().strftime(text)
            dset("time_format", "" if dash else text.strip())
            return await show(ev, "set", "✅ تم")
        except Exception:
            return await show(ev, "set", "❌ تنسيق غير صالح")
    if a == "btn_text":
        dset("source_button.text", text.strip()[:64] or "المصدر")
        return await show(ev, "set", "✅ تم")
    if a == "btn_url":
        url = text.strip()
        if re.fullmatch(r"@?[A-Za-z0-9_]{4,}", url):
            url = "https://t.me/" + url.lstrip("@")
        if url.startswith(("http://", "https://", "tg://")):
            dset("source_button.url", url)
            return await show(ev, "set", "✅ تم")
        return await show(ev, "set", "❌ رابط غير صالح")
    if a == "set_image":
        if dash:
            DEFAULT_IMG.unlink(missing_ok=True)
            return await show(ev, "set", "✅ حُذفت الصورة")
        if ev.photo:
            await ev.download_media(file=str(DEFAULT_IMG))
            return await show(ev, "set", "✅ حُفظت الصورة (محلياً على السيرفر)")
        PENDING[ev.sender_id] = st
        return await ev.respond("أرسل <b>صورة</b> أو - للحذف.", parse_mode="html")
    if a in ("add_extra", "set_fallback"):
        ident = text.strip().lstrip("@")
        try:
            await client.get_entity(ident)
        except Exception as e:
            return await show(ev, "bc", f"❌ تعذّر الوصول: {esc(str(e)[:80])}")
        if a == "add_extra":
            DATA["broadcast"]["extra_channels"].append(ident)
        else:
            DATA["broadcast"]["fallback_channel"] = ident
        mark_dirty()
        return await show(ev, "bc", "✅ تم")
    if a == "time_range":
        m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})\s*", text)
        if not m or int(m[1]) > 23 or int(m[3]) > 23 or int(m[2]) > 59 or int(m[4]) > 59:
            return await show(ev, "flt", "❌ صيغة غير صحيحة")
        DATA["filters"]["time"]["start"] = f"{int(m[1]):02d}:{m[2]}"
        DATA["filters"]["time"]["end"] = f"{int(m[3]):02d}:{m[4]}"
        mark_dirty()
        return await show(ev, "flt", "✅ تم")
    return await show(ev, back)


async def on_admin_msg(ev):
    if ev.sender_id not in ADMIN_IDS:
        return
    text = (ev.raw_text or "").strip()
    st = PENDING.pop(ev.sender_id, None)
    if text.startswith("/"):
        return await show(ev, "main")
    if st:
        return await handle_pending(ev, st, text)
    await show(ev, "main")


async def do_action(ev, act):
    if act == "power":
        DATA["enabled"] = not DATA["enabled"]
        mark_dirty()
        return await show(ev, "main")
    if act == "now":
        await out(ev, "⏳ جارٍ نشر آخر خبر من كل مصدر...", None)
        return await show(ev, "main", await publish_latest_now())
    if act == "test":
        await out(ev, "⏳ جارٍ الاختبار...", None)
        try:
            msg = await test_publish()
        except Exception as e:
            msg = f"❌ فشل الاختبار: {esc(type(e).__name__)}: {esc(str(e)[:150])}"
        await refresh_perms()
        return await show(ev, "diag", msg)
    if act == "diag":
        await refresh_perms()
        return await show(ev, "diag")
    if act == "cancel":
        PENDING.pop(ev.sender_id, None)
        return await show(ev, "main")
    if act == "mode":
        order = ["auto", "bot", "user"]
        cur = DATA.get("publish_mode", "auto")
        dset("publish_mode", order[(order.index(cur) + 1) % 3])
        return await show(ev, "set")
    if act == "clrbc":
        DATA["broadcast"] = {"extra_channels": [], "fallback_channel": ""}
        mark_dirty()
        return await show(ev, "bc")


async def route(ev, p):
    k = p[0]
    if k == "p":
        PENDING.pop(ev.sender_id, None)
        return await show(ev, p[1])
    if k == "a":
        return await do_action(ev, p[1])
    if k == "s":
        keys = list(DATA["sources"])
        if p[1] == "add":
            return await ask(ev, "add_source", "src")
        i = int(p[2])
        if not 0 <= i < len(keys):
            return await show(ev, "src")
        key = keys[i]
        if p[1] == "t":
            DATA["sources"][key]["enabled"] = not DATA["sources"][key].get("enabled", True)
            mark_dirty()
            return await show(ev, "src")
        if p[1] == "d":
            return await out(ev, f"هل تريد حذف <b>{esc(DATA['sources'][key]['title'])}</b>؟",
                             [[B("✅ نعم، احذف", f"s:dd:{i}"), B("إلغاء", "p:src")]])
        if p[1] == "dd":
            for f in ("sources", "baseline", "seen"):
                DATA[f].pop(key, None)
            mark_dirty()
            return await show(ev, "src", "🗑 تم الحذف")
    if k == "t" and p[1] in TEMPLATES:
        DATA["template"] = p[1]
        mark_dirty()
        return await show(ev, "tpl")
    if k == "c":
        if p[1] == "list":
            return await show(ev, f"cl:{p[2]}")
        if p[1] == "add":
            return await ask(ev, {"bl": "bl_word", "rep": "rep_from", "kw": "kw_word"}[p[2]], f"cl:{p[2]}")
        if p[1] == "del":
            lst = DATA[CONTENT[p[2]][1]]
            if 0 <= int(p[3]) < len(lst):
                lst.pop(int(p[3]))
                mark_dirty()
            return await show(ev, f"cl:{p[2]}")
    if k == "x" and p[1] in TOGGLES:
        path = TOGGLES[p[1]][0]
        dset(path, not dget(path))
        return await show(ev, p[2])
    if k == "f":
        if p[1] == "media":
            m = DATA["filters"]["media"]
            m["mode"] = "without" if m.get("mode") == "with" else "with"
        elif p[1] == "lang":
            al = DATA["filters"]["lang"]["allowed"]
            if p[2] in al and len(al) > 1:
                al.remove(p[2])
            elif p[2] not in al:
                al.append(p[2])
        mark_dirty()
        return await show(ev, "flt")
    if k == "e" and p[1] in EDIT_MAP:
        action, back = EDIT_MAP[p[1]]
        return await ask(ev, action, back)


async def on_cb(ev):
    if ev.sender_id not in ADMIN_IDS:
        return await ev.answer("غير مصرّح", alert=True)
    try:
        await ev.answer()
    except Exception:
        pass
    try:
        await route(ev, ev.data.decode().split(":"))
    except errors.MessageNotModifiedError:
        pass
    except Exception as e:
        log.error(f"callback: {e}", exc_info=True)
        try:
            await show(ev, "main", f"❌ خطأ: {esc(str(e)[:120])}")
        except Exception:
            pass


# ============================================================
# التشغيل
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


def make_client(session):
    return TelegramClient(session, API_ID, API_HASH, connection_retries=-1, retry_delay=3,
                          auto_reconnect=True, request_retries=5, flood_sleep_threshold=60)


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
        log.error("❌ API_ID / API_HASH / SESSION_STRING ناقصة.")
        return
    if not ADMIN_IDS:
        log.warning("⚠️ ADMIN_IDS فارغة — لوحة التحكم لن تعمل.")

    DATA = load_local()
    remote = await gist_load()
    if remote:
        deep_merge(DATA, remote)
        DATA = normalize_data(DATA)
        log.info("تم تحميل البيانات من Gist")

    await start_ping_server()

    client = make_client(StringSession(SESSION_STRING))
    await client.start()
    me = await client.get_me()
    PREMIUM = bool(getattr(me, "premium", False))
    RT["me"] = me.first_name or str(me.id)
    log.info(f"الحساب: {RT['me']} (premium={PREMIUM})")
    await client.get_dialogs()

    try:
        TARGET_ENT = await client.get_entity(TARGET_IDENT)
        RT["target_title"] = getattr(TARGET_ENT, "title", TARGET)
        log.info(f"✅ القناة الهدف: {RT['target_title']}")
    except Exception as e:
        log.error(f"❌ لا يمكن الوصول إلى {TARGET}: {e}")
        return

    # مصادر بلا baseline (بعد فقدان البيانات) → لا نغرق القناة بأخبار قديمة
    for key in list(DATA["sources"]):
        if key not in DATA["baseline"]:
            try:
                last = await client.get_messages(int(key), limit=1)
                DATA["baseline"][key] = last[0].id if last else 0
            except Exception:
                pass

    client.add_event_handler(on_new, events.NewMessage())
    client.add_event_handler(on_album, events.Album())

    if BOT_TOKEN:
        try:
            bot = make_client(StringSession())
            await bot.start(bot_token=BOT_TOKEN)
            if ADMIN_IDS:
                bot.add_event_handler(on_admin_msg, events.NewMessage(func=lambda e: e.is_private))
                bot.add_event_handler(on_cb, events.CallbackQuery())
            log.info("✅ البوت يعمل")
        except Exception as e:
            log.error(f"البوت فشل: {e}")
            bot = None

    await refresh_perms()
    log.info(f"صلاحية النشر — الحساب: {RT['user_can_post']} | البوت: {RT['bot_can_post']}")
    if not (RT["user_can_post"] or RT["bot_can_post"]):
        log.error(f"❌ لا توجد صلاحية نشر في {TARGET}! أضف الحساب أو البوت كمشرف (نشر الرسائل).")

    asyncio.create_task(saver_loop())
    asyncio.create_task(poller())
    asyncio.create_task(watchdog())

    log.info(f"🚀 يعمل — المصادر: {len(DATA['sources'])} → {TARGET} | فحص كل {POLL_SECONDS}ث | عمر أقصى {MAX_AGE_MIN}د")
    try:
        await client.run_until_disconnected()
    finally:
        await flush()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "login":
        asyncio.run(login_mode())
    else:
        asyncio.run(main())
