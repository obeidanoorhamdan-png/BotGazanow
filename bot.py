# -*- coding: utf-8 -*-
"""
بوت نشر الأخبار الاحترافي - الإصدار 15
==========================================
المتطلبات:   pip install "telethon>=1.37" aiohttp cryptg
المتغيرات:   API_ID, API_HASH, SESSION_STRING, TARGET_CHANNEL, BOT_TOKEN, ADMIN_IDS
اختيارية:    GIST_ID, GITHUB_TOKEN, PORT, TZ_NAME, POLL_MIN_AGE, POST_DELAY, MAX_MEDIA_MB
             AI_ENABLED, MISTRAL_URL, API_KEY, MODEL_CHAT, AI_TIMEOUT, AI_MAX_TOKENS

الجديد في 15:
  • AI: إعادة صياغة احترافية عبر Mistral API
  • AI: كشف تشابه/تحديث/مكرر ذكي
  • AI: اختيار إيموجي حسب الموضوع
  • AI: ردود تلقائية على المستخدمين
  • Fallback: Jaccard + MD5 + ذاكرة أرقام عند تعطل AI
  • إيموجي بريميوم (<tg-emoji>) تلقائي للـ Premium
  • #عاجل_الأن و #محدث تلقائياً حسب التحليل
  • ردّ على الخبر الأصلي عند التحديث
  • زر إعادة نشر + صفحة الأخبار المنشورة
  • صفحة قيد الانتظار للمستخدمين (3 ردود ثم انتظار)
  • التوقيع اختياري (معطل افتراضياً) — الأدمن يفعّله
  • إحصائيات AI + سجل AI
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
import difflib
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
except Exception:
    ZoneInfo = None

# ============================================================
# الإعدادات
# ============================================================
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()
TARGET = os.getenv("TARGET_CHANNEL", "-1001752658490").strip().lstrip("@")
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

POLL_MIN_AGE = int(os.getenv("POLL_MIN_AGE", "2"))
POST_DELAY = float(os.getenv("POST_DELAY", "1.2"))
MAX_RETRIES = 5
MAX_MEDIA_BYTES = int(os.getenv("MAX_MEDIA_MB", "200")) * 1024 * 1024
DEDUP_TTL = 24 * 3600
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096

# ---- AI Config ----
AI_ENABLED = os.getenv("AI_ENABLED", "1") == "1"
AI_URL = os.getenv("MISTRAL_URL", "https://codex-relay.codes/v1/chat/completions")
AI_KEY = os.getenv("API_KEY", "").strip()
AI_MODEL = os.getenv("MODEL_CHAT", "gpt-6-luna")
AI_TIMEOUT = int(os.getenv("AI_TIMEOUT", "25"))
AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "1200"))

# ---- Auto-reply ----
AUTOREPLY_MAX = 3          # 3 ردود ثم انتظار صاحب الحساب
AUTOREPLY_COOLDOWN = 5 * 60  # 5 دقائق بين كل رد

SPEED_FAST, SPEED_NORMAL, SPEED_SLOW, SPEED_IDLE = 5, 10, 20, 60

DATA_FILE = Path("data.json")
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

# ============================================================
# Premium Emoji Map
# ============================================================
PREMIUM_EMOJI_IDS = {
    "✅": "6023660820544623088",
    "🔥": "5999340396432333728",
    "❌": "6037570896766438989",
    "⚡": "6026367225466720832",
    "💳": "5971944878815317190",
    "💠": "5971837723676249096",
    "📝": "6023660820544623088",
    "🌐": "6026367225466720832",
    "🎯": "5974235702701853774",
    "🤖": "6057466460886799210",
    "🤵": "4949560993840629085",
    "💰": "5971944878815317190",
    "⏸️": "6001440193058444284",
    "▶️": "6285315214673975495",
    "🛑": "5420323339723881652",
    "📊": "5971837723676249096",
    "📦": "6066395745139824604",
    "📋": "5974235702701853774",
    "🔄": "5971837723676249096",
    "⏳": "5971837723676249096",
    "🚀": "6282977077427702833",
    "⚠️": "5420323339723881652",
    "💎": "6023660820544623088",
}

# إيموجي حسب موضوع الخبر
TOPIC_EMOJI = {
    "war": "⚔️",
    "peace": "🕊️",
    "politics": "🎯",
    "econ": "📊",
    "military": "💠",
    "general": "📰",
    "breaking": "🔴",
    "update": "📝",
}

# إيموجي أخبار إضافية (تُستخدم كنص عادي إن لم يكن Premium)
NEWS_EMOJI_EXTRA = {
    "breaking": "🔴",
    "update": "✏️",
    "urgent": "⚡",
    "news": "📰",
    "war": "⚔️",
    "peace": "🕊️",
    "politics": "🏛️",
    "econ": "💰",
    "military": "🛡️",
    "health": "🏥",
    "sport": "⚽",
    "weather": "🌤️",
    "fire": "🔥",
    "explosion": "💥",
    "warning": "⚠️",
    "success": "✅",
    "fail": "❌",
}

# ============================================================
# Helpers
# ============================================================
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
    "publish_mode": "auto",
    "prefix": "",
    "suffix": "",
    "time_format": "%I:%M %p",
    "hide_source_links": True,
    "convert_mentions": False,
    "strip_emoji": False,
    "auto_translate": True,
    "filters": {
        "lang": {"enabled": False, "allowed": ["ar", "en"]},
        "media": {"enabled": False, "mode": "with"},
    },
    "notifications": {
        "on_post": False, "on_error": True, "on_blocked": True,
        "on_conn_lost": True, "on_user_msg": True,
    },
    "broadcast": {"extra_channels": [], "fallback_channel": ""},
    # ---- الجديد ----
    "ai_enabled": True,
    "ai_log": [],                # [{ts, action, ok, duration, preview}]
    "ai_stats": {
        "rewrites": 0, "updates": 0, "duplicates": 0,
        "urgent": 0, "errors": 0, "skipped": 0,
    },
    "published": [],             # [{msg_id, text, summary, ts, source, numbers, topic}]
    "pending_users": {},         # {uid: {user_name, username, reply_count, last_ts, last_msg, pending, owner_replied}}
    "blocked_users": [],         # [uid, ...]
    "signature_enabled": False,  # ← معطل افتراضياً
    "signature_text": "",        # ← الأدمن يضعه
    "autoreply_enabled": True,
    "auto_conv_msg": True,       # رسالة "محادثة آلية"
    "premium_emoji": True,       # استخدام <tg-emoji> إذا الحساب Premium
    "stats": {
        "posted": 0, "skipped": 0, "errors": 0, "per_source": {}, "history": [],
        "since": datetime.now().isoformat(),
    },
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
ACTIVITY: dict = {}
RT = {
    "user_can_post": False, "bot_can_post": False,
    "last_poll": 0.0, "last_error": "", "me": "",
    "target_title": "", "started": time.time(),
}

URGENT = "🔴 عاجل الآن\n\n"
MY_USER = TARGET.lower()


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
    return DATA["stats"]["per_source"].setdefault(
        key, {"posted": 0, "skipped": 0, "errors": 0})


def normalize_data(d: dict) -> dict:
    # migration existing
    bl = []
    for item in d.get("blacklist", []):
        if isinstance(item, str):
            bl.append({"word": item, "replacement": ""})
        elif isinstance(item, dict) and item.get("word"):
            bl.append({"word": item["word"], "replacement": item.get("replacement", "")})
    d["blacklist"] = bl
    for v in d.get("sources", {}).values():
        v.setdefault("enabled", True)
        v.setdefault("snooze_until", 0)
    if d.get("template") not in TEMPLATES:
        d["template"] = "classic"
    if "filters" in d and "time" in d["filters"]:
        d["filters"].pop("time", None)
    if d.get("translate") and "enabled" in d["translate"]:
        d["auto_translate"] = bool(d["translate"].get("enabled")) or d.get("auto_translate", True)
        d.pop("translate", None)
    # new fields
    d.setdefault("ai_enabled", True)
    d.setdefault("ai_log", [])
    d.setdefault("ai_stats", {"rewrites": 0, "updates": 0, "duplicates": 0,
                              "urgent": 0, "errors": 0, "skipped": 0})
    d.setdefault("published", [])
    d.setdefault("pending_users", {})
    d.setdefault("blocked_users", [])
    d.setdefault("signature_enabled", False)
    d.setdefault("signature_text", "")
    d.setdefault("autoreply_enabled", True)
    d.setdefault("auto_conv_msg", True)
    d.setdefault("premium_emoji", True)
    return d


def load_local() -> dict:
    d = json.loads(json.dumps(DEFAULT))
    if DATA_FILE.exists():
        try:
            deep_merge(d, json.loads(DATA_FILE.read_text(encoding="utf-8")))
        except Exception as e:
            log.error(f"قراءة data.json فشلت: {e}")
    return normalize_data(d)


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
                    f = (await r.json()).get("files", {}).get("data.json")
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
                json={"files": {"data.json": {
                    "content": json.dumps(d, ensure_ascii=False)}}},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as r:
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


async def cleanup_loop():
    while True:
        await asyncio.sleep(86400)
        try:
            for k in list(DATA["seen"]):
                DATA["seen"][k] = DATA["seen"][k][-200:]
            now = time.time()
            DATA["recent"] = {k: v for k, v in DATA["recent"].items() if now - v < DEDUP_TTL}
            DATA["stats"]["history"] = DATA["stats"]["history"][-200:]
            DATA["ai_log"] = DATA["ai_log"][-50:]
            mark_dirty()
            log.info("🧹 تنظيف يومي مكتمل")
        except Exception as e:
            log.warning(f"cleanup: {e}")


# ============================================================
# تنظيف النص (نفس الإصدار 14)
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
    def sub(m):
        name = m.group(0).lstrip("@").lower()
        return m.group(0) if name == MY_USER else ""
    out = re.sub(r"(?<![\w/@.])@[A-Za-z][A-Za-z0-9_]{3,31}", sub, text)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def convert_mentions_to_links(text: str) -> str:
    def rep(m):
        name = m.group(1)
        if name.lower() == MY_USER:
            return f'<a href="https://t.me/{name}"><b>@{name}</b></a>'
        return ""
    return re.sub(r"(?<![\w/@.])@([A-Za-z][A-Za-z0-9_]{3,31})", rep, text)


def clean_html(h: str) -> str:
    def anchor_sub(m):
        href, txt = m.group(1), m.group(2)
        if MY_USER in href.lower():
            return m.group(0)
        if TG_HREF.search(href) or URL.search(href):
            return MARK
        return txt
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
    "classic":  "عنوان عريض ثم النص",
    "headline": "عنوان عريض + النص داخل اقتباس",
    "modern":   "كل الخبر داخل اقتباس",
    "breaking": "عاجل: عنوان ضخم + فاصل",
}


def apply_template(h: str) -> str:
    tpl = DATA.get("template", "classic")
    if not h:
        return h
    if tpl == "breaking":
        first, _, rest = h.partition("\n")
        rest = rest.strip()
        if rest:
            return f"<b><u>{first}</u></b>\n\n{rest}"
        return f"<b><u>{h}</u></b>"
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
            h = f"{h}\n\n🕐 {esc(dt.astimezone(TZ).strftime(fmt))}"
        except Exception:
            pass
    pre, suf = DATA.get("prefix") or "", DATA.get("suffix") or ""
    if pre:
        h = f"{pre}\n{h}"
    if suf:
        h = f"{h}\n{suf}"
    return h


def signature_html() -> str:
    """التوقيع — معطل افتراضياً، يُفعّله الأدمن."""
    if not DATA.get("signature_enabled"):
        return ""
    txt = (DATA.get("signature_text") or "").strip()
    if not txt:
        return ""
    return f"\n\n━━━━━━━━━━━━━━━━\n{txt}"


# ============================================================
# تحويل الإيموجي إلى Premium
# ============================================================
def to_premium_emoji(html_text: str) -> str:
    """يستبدل الإيموجي بـ <tg-emoji> إذا الحساب Premium والتفعيل مفعل."""
    if not (PREMIUM and DATA.get("premium_emoji", True)):
        return html_text

    # استثنِ ما هو داخل <tg-emoji> بالفعل
    parts = re.split(r"(<tg-emoji[^>]*>.*?</tg-emoji>)", html_text, flags=re.S)

    def repl_emoji(m):
        e = m.group(0)
        eid = PREMIUM_EMOJI_IDS.get(e)
        if eid:
            return f'<tg-emoji emoji-id="{eid}">{e}</tg-emoji>'
        return e

    out = []
    for part in parts:
        if part.startswith("<tg-emoji"):
            out.append(part)
        else:
            # فقط استبدل الإيموجي الموجود في الخريطة (بأمان)
            for e, eid in PREMIUM_EMOJI_IDS.items():
                if e in part:
                    part = part.replace(e, f'<tg-emoji emoji-id="{eid}">{e}</tg-emoji>')
            out.append(part)
    return "".join(out)


# ============================================================
# AI Module
# ============================================================
def ai_available() -> bool:
    return bool(DATA.get("ai_enabled", True) and AI_KEY and AI_ENABLED)


async def ai_call(messages, max_tokens=800, temperature=0.3) -> str | None:
    if not ai_available():
        return None
    t0 = time.time()
    action = "chat"
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(
                AI_URL,
                headers={
                    "Authorization": f"Bearer {AI_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": AI_MODEL,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
                timeout=aiohttp.ClientTimeout(total=AI_TIMEOUT),
            ) as r:
                dur = time.time() - t0
                if r.status == 200:
                    data = await r.json()
                    content = (
                        data.get("choices", [{}])[0]
                        .get("message", {}).get("content", "")
                        .strip()
                    )
                    ai_log(action, True, dur)
                    return content
                else:
                    body = (await r.text())[:200]
                    log.warning(f"AI HTTP {r.status}: {body}")
                    ai_log(action, False, dur, f"HTTP {r.status}")
                    return None
    except asyncio.TimeoutError:
        ai_log(action, False, time.time() - t0, "timeout")
        log.warning(f"AI timeout {AI_TIMEOUT}s")
    except Exception as e:
        ai_log(action, False, time.time() - t0, str(e)[:60])
        log.warning(f"AI error: {e}")
    return None


def ai_log(action: str, ok: bool, duration: float, preview: str = ""):
    DATA.setdefault("ai_log", []).append({
        "ts": time.time(), "action": action, "ok": ok,
        "duration": round(duration, 2), "preview": preview[:80],
    })
    DATA["ai_log"] = DATA["ai_log"][-50:]
    mark_dirty()


# ---- AI: Rewrite ----
AI_REWRITE_SYSTEM = (
    "أنت محرر أخبار محترف لقناة إخبارية عربية. "
    "مهمتك: إعادة صياغة النص بأسلوب إخباري راقٍ ومختصر واحترافي. "
    "القواعد الصارمة:\n"
    "1. حافظ على الحقائق والأرقام والأسماء كما هي تماماً.\n"
    "2. احذف الروابط والإعلانات والترويج (@mentions, t.me, promo).\n"
    "3. لا تُضف معلومات غير موجودة.\n"
    "4. اكتب بالعربية الفصحى.\n"
    "5. أخرج النص المُعاد صياغته فقط، بدون أي مقدمات أو شرح.\n"
    "6. اجعل السطر الأول عنواناً قوياً (≤100 حرف).\n"
    "7. الباقي في فقرة أو فقرتين مختصرتين.\n"
)


async def ai_rewrite(text: str) -> str | None:
    if not ai_available() or not text.strip():
        return None
    log.info(f"🧠 AI rewrite ({len(text)} chars)...")
    out = await ai_call([
        {"role": "system", "content": AI_REWRITE_SYSTEM},
        {"role": "user", "content": text[:4000]},
    ], max_tokens=AI_MAX_TOKENS, temperature=0.3)
    if out:
        DATA["ai_stats"]["rewrites"] = DATA["ai_stats"].get("rewrites", 0) + 1
        mark_dirty()
    return out


# ---- AI: Classify (new/update/duplicate + urgent + topic) ----
AI_CLASSIFY_SYSTEM = (
    "أنت محلل أخبار. ستتلقى خبراً جديداً وقائمة أخبار منشورة سابقاً.\n"
    "أعد JSON فقط (بدون أي نص إضافي) بالشكل:\n"
    '{"type": "new"|"update"|"duplicate", "urgent": true|false, '
    '"topic": "war"|"peace"|"politics"|"econ"|"military"|"health"|'
    '"sport"|"weather"|"fire"|"explosion"|"general", '
    '"related_index": 0|1|2|...|null, "summary": "≤80 حرف"}\n\n'
    "قواعد:\n"
    "- duplicate: نفس الخبر تماماً منشور سابقاً.\n"
    "- update: نفس الموضوع لكن الأرقام/التفاصيل تغيّرت (مثل 3 شهداء → 2).\n"
    "  في هذه الحالة related_index = فهرس الخبر السابق في القائمة.\n"
    "- new: خبر جديد تماماً.\n"
    "- urgent: يحتوي كلمات عاجلة/طارئة/حدث كبير.\n"
)


async def ai_classify(text: str) -> dict:
    """returns {type, urgent, topic, related_index, summary}"""
    if not ai_available() or not text.strip():
        return _fallback_classify(text)

    history = DATA.get("published", [])[-30:]
    hist_lines = []
    for i, p in enumerate(history):
        s = (p.get("summary") or p.get("text", ""))[:120].replace("\n", " ")
        hist_lines.append(f"[{i}] {s}")
    hist_txt = "\n".join(hist_lines) if hist_lines else "(لا يوجد)"

    out = await ai_call([
        {"role": "system", "content": AI_CLASSIFY_SYSTEM},
        {"role": "user", "content": f"الخبر الجديد:\n{text[:1500]}\n\nالمنشورة:\n{hist_txt}"},
    ], max_tokens=400, temperature=0.1)

    if out:
        try:
            # Extract JSON block
            m = re.search(r"\{.*\}", out, re.S)
            if m:
                r = json.loads(m.group(0))
                idx = r.get("related_index")
                if idx is not None:
                    try:
                        idx = int(idx)
                    except Exception:
                        idx = None
                return {
                    "type": r.get("type", "new"),
                    "urgent": bool(r.get("urgent", False)),
                    "topic": r.get("topic", "general"),
                    "related_index": idx,
                    "summary": (r.get("summary") or "")[:120],
                }
        except Exception as e:
            log.warning(f"AI classify parse error: {e}")
            ai_log("classify", False, 0, "parse")

    return _fallback_classify(text)


def _fallback_classify(text: str) -> dict:
    """كشف بدون AI — Jaccard + ذاكرة أرقام + كلمات عاجلة."""
    t = (text or "").strip()
    if not t:
        return {"type": "new", "urgent": False, "topic": "general",
                "related_index": None, "summary": ""}

    urgent = _detect_urgent(t)
    topic = _detect_topic(t)
    new_nums = set(re.findall(r"\d+", t))
    new_words = set(re.findall(r"\w+", t.lower()))

    # بحث في المنشورات السابقة
    best_idx, best_jac, best_num_match = None, 0.0, False
    history = DATA.get("published", [])[-30:]
    for i, p in enumerate(history):
        prev = p.get("text", "")
        prev_words = set(re.findall(r"\w+", prev.lower()))
        if not prev_words or not new_words:
            continue
        inter = len(new_words & prev_words)
        union = len(new_words | prev_words)
        jac = inter / union if union else 0.0

        if jac >= 0.85:
            return {"type": "duplicate", "urgent": urgent, "topic": topic,
                    "related_index": i, "summary": prev[:80]}

        # تحديث: نفس الموضوع لكن الأرقام مختلفة
        if jac >= 0.55:
            prev_nums = set(p.get("numbers", []) or re.findall(r"\d+", prev))
            if new_nums and prev_nums and new_nums != prev_nums and (new_nums & prev_nums):
                if jac > best_jac:
                    best_idx, best_jac, best_num_match = i, jac, True
            elif jac > best_jac and best_idx is None:
                best_idx, best_jac = i, jac

    if best_num_match and best_idx is not None:
        return {"type": "update", "urgent": urgent, "topic": topic,
                "related_index": best_idx, "summary": t[:80]}

    return {"type": "new", "urgent": urgent, "topic": topic,
            "related_index": None, "summary": t[:80]}


def _detect_urgent(t: str) -> bool:
    pats = [
        r"عاجل", r"الآن", r"الان", r"فوري", r"طارئ", r"طارئة",
        r"breaking", r"urgent", r"الآنَ",
    ]
    return any(re.search(p, t, re.I) for p in pats)


def _detect_topic(t: str) -> str:
    t_low = t.lower()
    topics = [
        ("war", [r"حرب", r"قصف", r"غارة", r"اشتباك", r"معركة", r"شهيد", r"شهداء"]),
        ("peace", [r"سلام", r"هدنة", r"وقف.*نار", r"اتفاق", r"مفاوضات"]),
        ("military", [r"جيش", r"عسكر", r"قوات", r"كتيبة", r"لواء"]),
        ("politics", [r"سياس", r"رئيس", r"وزير", r"برلمان", r"انتخاب"]),
        ("econ", [r"اقتصاد", r"دولار", r"يورو", r"سوق", r"بورصة", r"أسهم", r"نفط"]),
        ("health", [r"صحة", r"طبي", r"مستشفى", r"وباء", r"فيروس"]),
        ("sport", [r"رياض", r"كرة", r"مباراة", r"دوري", r"منتخب"]),
        ("weather", [r"طقس", r"مناخ", r"أمطار", r"حرارة"]),
        ("fire", [r"حريق", r"احتراق"]),
        ("explosion", [r"انفجار", r"تفجير"]),
    ]
    for name, pats in topics:
        if any(re.search(p, t_low) for p in pats):
            return name
    return "general"


# ---- AI: Reply ----
AI_REPLY_SYSTEM = (
    "أنت مساعد خدمة عملاء لقناة أخبار. "
    "أجب على رسالة المستخدم بالعربية بأسلوب مهذب ومختصر (سطر إلى سطرين). "
    "إذا كانت ترحيباً، رحّب. إذا كانت سؤالاً، أجب. "
    "إذا كانت شكوى، اعتذر ووعد بالمتابعة. "
    "لا تذكر أنك AI. لا تُطِل. أخرج نص الرد فقط."
)


async def ai_reply(user_msg: str) -> str | None:
    if not ai_available() or not user_msg.strip():
        return None
    return await ai_call([
        {"role": "system", "content": AI_REPLY_SYSTEM},
        {"role": "user", "content": user_msg[:1500]},
    ], max_tokens=200, temperature=0.5)


def fallback_reply(user_msg: str) -> str:
    msg = (user_msg or "").strip().lower()
    if any(w in msg for w in ["مرحبا", "مرحباً", "أهلا", "أهلاً", "هلا", "السلام", "سلام", "hi", "hello", "hey"]):
        return "أهلاً وسهلاً بك! 🌹 كيف يمكنني مساعدتك؟"
    if any(w in msg for w in ["شكرا", "شكراً", "مشكور", "thanks", "thx"]):
        return "العفو! 🌹 في خدمتك دائماً."
    if any(w in msg for w in ["كيف حالك", "شلونك", "كيفك", "how are you"]):
        return "بخير والحمد لله، شكراً لسؤالك! 🌹"
    if any(w in msg for w in ["متى", "وقت", "متى ينشر", "موعد"]):
        return "ننشر الأخبار على مدار الساعة 24/7. تابعنا 🌹"
    if any(w in msg for w in ["مصدر", "أين", "من أين"]):
        return "المصادر من قنوات إخبارية موثوقة. 🌹"
    if any(w in msg for w in ["مشكلة", "شكوى", "خطأ", "problem", "issue"]):
        return "نعتذر عن أي إزعاج. سنراجع الأمر في أقرب وقت. 🌹"
    return "شكراً لتواصلك! سيتم الرد عليك من قِبل صاحب القناة في أقرب وقت. 🌹"


# ============================================================
# Building HTML with AI
# ============================================================
async def translate_text(text: str, to: str = "en") -> str:
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(
                "https://translate.googleapis.com/translate_a/single",
                params={"client": "gtx", "sl": "auto", "tl": to, "dt": "t", "q": text[:4500]},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as r:
                if r.status == 200:
                    data = await r.json()
                    return "".join(seg[0] for seg in data[0] if seg[0])
    except Exception as e:
        log.warning(f"ترجمة: {e}")
    return ""


async def build_html_base(m):
    """بناء HTML أساسي (نفس الإصدار 14)."""
    h = normalize_tags(tl_html.unparse(m.raw_text, m.entities or []))
    if DATA.get("hide_source_links", True):
        h = clean_html(h)
    h = re.sub(r"<tg-emoji\b[^>]*>(.*?)</tg-emoji>", r"\1", h, flags=re.S | re.I)
    if DATA.get("strip_emoji", False):
        h = strip_emoji(h)
    h = convert_mentions_to_links(h) if DATA.get("convert_mentions") else remove_mentions(h)
    h = apply_keywords(apply_replacements(h))
    h = h.strip()
    core = tl_html.parse(h)[0] if h else ""
    return h, core


async def build_html_v15(m, ai_result: dict | None = None):
    """
    بناء HTML النهائي مع AI + Fallback.
    ai_result: نتيجة ai_classify (إن وُجدت).
    """
    h, core = await build_html_base(m)
    if not h:
        return "", "", ai_result or _fallback_classify("")

    # ---- 1) AI rewrite ----
    plain_text = core.strip()
    rewritten_html = None
    if ai_available() and plain_text:
        rewritten = await ai_rewrite(plain_text)
        if rewritten:
            rewritten_html = esc(rewritten).replace("\n", "\n")
            # نحافظ على شكل العنوان: أول سطر bold
            lines = rewritten.split("\n", 1)
            if len(lines) == 2 and lines[1].strip():
                rewritten_html = f"<b>{esc(lines[0])}</b>\n{esc(lines[1])}"
            else:
                rewritten_html = esc(rewritten)
            # ترجمة بعد إعادة الصياغة
            core = rewritten
    elif not ai_available():
        # fallback: تنظيف بسيط
        pass

    # ---- 2) Translate ----
    if DATA.get("auto_translate") and core:
        lang = detect_lang(core)
        if lang == "ar":
            en = await translate_text(core, "en")
            if en:
                base_html = rewritten_html if rewritten_html else h
                h = f"{base_html}\n\n➖➖➖➖➖➖➖➖\n\n🇬🇧 <b>English</b>\n{esc(en)}"
        else:
            ar = await translate_text(core, "ar")
            if ar:
                base_html = rewritten_html if rewritten_html else h
                h = f"🇸🇦 <b>العربية</b>\n{esc(ar)}\n\n➖➖➖➖➖➖➖➖\n\n{base_html}"
    elif rewritten_html:
        h = rewritten_html

    # ---- 3) Apply template ----
    h = apply_template(h)

    # ---- 4) Tags (#عاجل_الأن / #محدث) + emoji ----
    if ai_result:
        tags = []
        if ai_result.get("urgent"):
            tags.append("#عاجل_الأن")
            DATA["ai_stats"]["urgent"] = DATA["ai_stats"].get("urgent", 0) + 1
        if ai_result.get("type") == "update":
            tags.append("#محدث")
            DATA["ai_stats"]["updates"] = DATA["ai_stats"].get("updates", 0) + 1

        # إيموجي الموضوع
        topic = ai_result.get("topic", "general")
        emoji = NEWS_EMOJI_EXTRA.get(topic, "📰")
        if ai_result.get("urgent"):
            emoji = NEWS_EMOJI_EXTRA.get("breaking", "🔴")
        if ai_result.get("type") == "update":
            emoji = NEWS_EMOJI_EXTRA.get("update", "✏️")

        # نضيف الإيموجي في بداية العنوان
        first_line_end = h.find("\n")
        if first_line_end > 0 and h.startswith("<b>"):
            # بعد <b> مباشرة
            h = h[:3] + f"{emoji} " + h[3:]
        else:
            h = f"{emoji} {h}"

        if tags:
            tag_str = " ".join(tags)
            h = f"{tag_str}\n\n{h}"

    # ---- 5) Decorations ----
    h = add_decorations(h, m.date)

    # ---- 6) Premium emoji ----
    h = to_premium_emoji(h)

    return h.strip(), core, (ai_result or {})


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


def passes_lang_filter(text: str) -> bool:
    f = DATA["filters"]["lang"]
    return True if not f.get("enabled") else detect_lang(text) in f.get("allowed", ["ar", "en"])


def passes_media_filter(has_media: bool) -> bool:
    f = DATA["filters"]["media"]
    if not f.get("enabled"):
        return True
    return has_media if f.get("mode") == "with" else (not has_media)


# ============================================================
# منع التكرار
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
    if len(r) > 2000:
        for k, _ in sorted(r.items(), key=lambda kv: kv[1])[:200]:
            r.pop(k, None)


# ============================================================
# الإرسال
# ============================================================
def split_message(text: str, ents, limit: int = TEXT_LIMIT):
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


async def _send(cl, ent, html_text: str, items, as_bot: bool, reply_to=None):
    body = html_text + signature_html()
    plain, ents = tl_html.parse(body) if body else ("", [])
    sent = []

    async def send_text():
        chunks = split_message(plain, ents)
        for idx, (t, e) in enumerate(chunks):
            for attempt in range(3):
                try:
                    sent.append(await cl.send_message(
                        ent, t, formatting_entities=e,
                        link_preview=False, buttons=None,
                        reply_to=(reply_to if idx == 0 else None)))
                    break
                except errors.FloodWaitError as fw:
                    wait = min(fw.seconds + 2, 120)
                    log.warning(f"⏳ FloodWait {fw.seconds}ث على النشر")
                    await asyncio.sleep(wait)
                except Exception:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2 ** attempt)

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
                sent.append(await cl.send_file(
                    ent, files[0], caption=caption,
                    parse_mode="html", buttons=None, reply_to=reply_to))
            else:
                res = await cl.send_file(
                    ent, files,
                    caption=[caption] + [""] * (len(files) - 1),
                    parse_mode="html", reply_to=reply_to)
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


async def deliver(ident, html_text: str, items, allow_bot: bool = True, reply_to=None):
    last = None
    for mode in publish_order(allow_bot):
        cl = bot if mode == "bot" else client
        try:
            ent = await get_ent(cl, ident)
            sent = await _send(cl, ent, html_text, items,
                               as_bot=(mode == "bot"), reply_to=reply_to)
            return mode, cl, ent, sent
        except Exception as e:
            last = e
            ENTS.pop((id(cl), str(ident)), None)
            RT["last_error"] = f"{mode}: {type(e).__name__}: {e}"
            log.warning(f"النشر عبر {mode} فشل: {type(e).__name__}: {e}")
            if mode == "bot" and isinstance(e, (
                errors.ChatAdminRequiredError, errors.ChatWriteForbiddenError,
                errors.ChannelPrivateError, errors.UserNotParticipantError,
            )):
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
# منطق النشر (محدَّث)
# ============================================================
def is_media(m) -> bool:
    return isinstance(m.media, (types.MessageMediaPhoto, types.MessageMediaDocument))


async def skip(key: str, why: str, preview: str = ""):
    DATA["stats"]["skipped"] += 1
    pstat(key)["skipped"] += 1
    title = DATA["sources"].get(key, {}).get("title", key)
    log.info(f"⏭ تخطي ({why}) من {title}")
    if bot and ADMIN_IDS:
        prev = (preview or "").strip()
        if len(prev) > 300:
            prev = prev[:300] + "…"
        text = (f"⏭ <b>تخطي نشر</b>\n\n"
                f"📡 المصدر: <b>{esc(title)}</b>\n"
                f"🚫 السبب: <b>{esc(why)}</b>\n")
        if prev:
            text += f"\n📝 المعاينة:\n<blockquote>{esc(prev)}</blockquote>"
        for admin in ADMIN_IDS:
            try:
                await bot.send_message(admin, text, parse_mode="html")
            except Exception:
                pass


def _find_published_by_index(idx: int) -> dict | None:
    """يعيد الخبر المنشور بالفهرس."""
    pub = DATA.get("published", [])
    if idx is None or idx < 0 or idx >= len(pub):
        return None
    return pub[idx]


async def publish(key, msgs):
    title = DATA["sources"].get(key, {}).get("title", key)
    text_msg = next((m for m in msgs if m.raw_text), None)
    raw = text_msg.raw_text if text_msg else ""
    preview = (raw or "").strip()

    # 1) blacklist
    hit = match_blacklist(raw)
    if hit:
        await skip(key, f"كلمة محظورة: {hit['word']}", preview)
        await notify("blocked", f"⛔ خبر محظور من <b>{esc(title)}</b>\n"
                                f"بسبب: <code>{esc(hit['word'])}</code>")
        repl = (hit.get("replacement") or "").strip()
        if repl:
            await deliver(TARGET_IDENT, repl, [])
        return

    # 2) lang filter
    if not passes_lang_filter(raw):
        await skip(key, f"فلتر اللغة ({detect_lang(raw)})", preview)
        return

    # 3) media filter
    media_msgs = [m for m in msgs if is_media(m)]
    if not passes_media_filter(bool(media_msgs)):
        mode = "مع وسائط فقط" if DATA["filters"]["media"].get("mode") == "with" else "بدون وسائط"
        await skip(key, f"فلتر الوسائط ({mode})", preview)
        return

    if not text_msg and not media_msgs:
        await skip(key, "لا نص ولا وسائط", preview)
        return

    # 4) AI classify (new/update/duplicate + urgent + topic)
    plain_for_classify = raw.strip()
    ai_result = _fallback_classify(plain_for_classify) if not ai_available() \
        else await ai_classify(plain_for_classify)

    # لو duplicate → تخطي
    if ai_result.get("type") == "duplicate":
        DATA["ai_stats"]["duplicates"] = DATA["ai_stats"].get("duplicates", 0) + 1
        await skip(key, "مكرر (كشف AI)", preview)
        return

    # 5) build HTML with AI
    if text_msg:
        html_text, core, ai_result = await build_html_v15(text_msg, ai_result)
    else:
        html_text, core = "", ""

    if not html_text and not media_msgs:
        await skip(key, "نص فارغ بعد التنظيف", preview)
        return

    # 6) sig-based dedup (fallback لو AI فشل)
    sig = sig_of(core, media_msgs)
    if DATA["dedup"] and sig and is_recent(sig):
        DATA["ai_stats"]["skipped"] = DATA["ai_stats"].get("skipped", 0) + 1
        await skip(key, "مكرر (بصمة)", preview)
        return

    # 7) reply_to if update
    reply_to = None
    if ai_result.get("type") == "update":
        rel = _find_published_by_index(ai_result.get("related_index"))
        if rel and rel.get("msg_id"):
            reply_to = rel["msg_id"]
            log.info(f"🔗 تحديث مربوط بالخبر {reply_to}")

    items = list(media_msgs)
    allow_bot = all((getattr(m.file, "size", 0) or 0) <= MAX_MEDIA_BYTES for m in media_msgs)

    # 8) publish
    bc = DATA["broadcast"]
    sent_msgs = []
    try:
        mode, cl, ent, sent = await deliver(
            TARGET_IDENT, html_text, items, allow_bot, reply_to=reply_to)
        sent_msgs = sent if isinstance(sent, list) else [sent]
    except Exception as e:
        fb = bc.get("fallback_channel")
        if not fb:
            raise
        _, _, _, sent = await deliver(fb, html_text, items, allow_bot, reply_to=None)
        sent_msgs = sent if isinstance(sent, list) else [sent]
        await notify("error",
                     f"⚠ فشل النشر بالقناة الأساسية فنُشر في الاحتياطية\n"
                     f"<code>{esc(str(e)[:150])}</code>")

    for ch in bc.get("extra_channels", []):
        try:
            await asyncio.sleep(1)
            await deliver(ch, html_text, items, allow_bot)
        except Exception as e:
            DATA["stats"]["errors"] += 1
            log.warning(f"نشر إلى {ch}: {e}")

    # 9) remember + save published
    if sig:
        remember(sig)
    st = DATA["stats"]
    st["posted"] += 1
    pstat(key)["posted"] += 1

    msg_id = sent_msgs[0].id if sent_msgs and hasattr(sent_msgs[0], "id") else None
    DATA["published"].append({
        "msg_id": msg_id,
        "text": core[:1500],
        "summary": ai_result.get("summary") or core[:80],
        "ts": time.time(),
        "source": title,
        "numbers": list(set(re.findall(r"\d+", core))),
        "topic": ai_result.get("topic", "general"),
        "type": ai_result.get("type", "new"),
        "urgent": ai_result.get("urgent", False),
    })
    DATA["published"] = DATA["published"][-50:]

    st["history"].append({
        "ts": datetime.now(TZ).isoformat(),
        "source": title,
        "preview": (core or "[وسائط]")[:80],
    })
    st["history"] = st["history"][-200:]

    log.info(f"✅ نُشر من: {title} (type={ai_result.get('type')}, "
             f"urgent={ai_result.get('urgent')}, topic={ai_result.get('topic')})")
    await notify("post", f"✅ نُشر من: <b>{esc(title)}</b>\n"
                          f"النوع: <code>{ai_result.get('type', 'new')}</code>")
    mark_dirty()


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
            log.error(f"فشل النشر (محاولة {RETRY[rid]}/{MAX_RETRIES}): {e}",
                      exc_info=True)
            await notify("error",
                         f"❌ فشل النشر من <b>{esc(src.get('title', key))}</b> "
                         f"(محاولة {RETRY[rid]}/{MAX_RETRIES})\n"
                         f"<code>{esc(str(e)[:200])}</code>")
            if done:
                RETRY.pop(rid, None)
        if done:
            for m in new:
                if m.id not in seen:
                    seen.append(m.id)
            del seen[:-500]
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


# ============================================================
# Auto-reply للمستخدمين
# ============================================================
async def on_user_private_message(ev):
    """يستقبل الرسائل الخاصة من المستخدمين (ليس الأدمن)."""
    uid = ev.sender_id
    if uid in ADMIN_IDS:
        return  # الأدمن يُعالَج في on_admin_msg
    if not DATA.get("autoreply_enabled", True):
        return
    if uid in DATA.get("blocked_users", []):
        return

    text = (ev.raw_text or "").strip()
    if not text:
        return

    p = DATA["pending_users"].setdefault(str(uid), {
        "user_name": ev.sender.first_name or str(uid),
        "username": ev.sender.username or "",
        "reply_count": 0,
        "last_ts": 0,
        "last_msg": "",
        "pending": True,
        "owner_replied": False,
    })
    p["user_name"] = ev.sender.first_name or str(uid)
    p["username"] = ev.sender.username or ""
    p["last_msg"] = text[:200]
    p["pending"] = True

    # إذا الأدمن رد → نسمح بردود جديدة
    if p.get("owner_replied", False):
        p["owner_replied"] = False
        p["reply_count"] = 0

    # حد الردود
    if p["reply_count"] >= AUTOREPLY_MAX:
        log.info(f"🤐 تجاوز حد الردود لـ {uid} — بانتظار الأدمن")
        # نُعلم الأدمن
        await notify("user_msg",
                     f"📩 رسالة جديدة من <b>{esc(p['user_name'])}</b> "
                     f"(@{esc(p['username']) or '—'}):\n"
                     f"<blockquote>{esc(text[:200])}</blockquote>\n"
                     f"⚠️ تجاوز {AUTOREPLY_MAX} ردود — يحتاج تدخل الأدمن.")
        mark_dirty()
        return

    # cooldown
    if p["last_ts"] and (time.time() - p["last_ts"] < AUTOREPLY_COOLDOWN):
        log.info(f"⏳ cooldown لـ {uid}")
        return

    # رد
    reply = None
    if ai_available():
        reply = await ai_reply(text)
    if not reply:
        reply = fallback_reply(text)

    if p["reply_count"] == 0 and DATA.get("auto_conv_msg", True):
        reply = f"🤖 <i>محادثة آلية — سيتم الرد عليك من قِبل صاحب الحساب.</i>\n\n{esc(reply)}"
    else:
        reply = esc(reply)

    try:
        await ev.respond(reply, parse_mode="html")
        p["reply_count"] += 1
        p["last_ts"] = time.time()
        mark_dirty()
    except Exception as e:
        log.warning(f"autoreply: {e}")

    # إشعار الأدمن
    await notify("user_msg",
                 f"📩 رسالة من <b>{esc(p['user_name'])}</b> "
                 f"(@{esc(p['username']) or '—'}):\n"
                 f"<blockquote>{esc(text[:200])}</blockquote>\n"
                 f"الرد #{p['reply_count']}")


# ============================================================
# النشاط والـ Poller (نفس الإصدار 14)
# ============================================================
def activity_for(key: str) -> dict:
    return ACTIVITY.setdefault(key, {
        "last_id": DATA["baseline"].get(key, 0),
        "speed": SPEED_NORMAL,
        "last_check": 0.0,
    })


def update_speed(key: str, new_count: int):
    a = activity_for(key)
    if new_count >= 3:
        a["speed"] = SPEED_FAST
    elif new_count >= 1:
        a["speed"] = SPEED_NORMAL
    else:
        a["speed"] = min(a["speed"] + 5, SPEED_IDLE)


async def poller():
    last_conn = True
    for key, src in list(DATA["sources"].items()):
        if DATA["baseline"].get(key, 0) == 0:
            try:
                msgs = await client.get_messages(int(key), limit=1)
                DATA["baseline"][key] = msgs[0].id if msgs else 0
                activity_for(key)["last_id"] = DATA["baseline"][key]
                log.info(f"🔧 baseline {src.get('title', key)} = {DATA['baseline'][key]}")
            except Exception as e:
                log.warning(f"baseline {key}: {e}")
            await asyncio.sleep(0.5)

    while True:
        try:
            if not client.is_connected():
                if last_conn:
                    last_conn = False
                    await notify("conn_lost", "⚠️ انقطع الاتصال...")
                try:
                    await client.connect()
                except Exception:
                    pass
                await asyncio.sleep(5)
                continue
            if not last_conn:
                last_conn = True
                log.info("✅ استُعيد الاتصال")

            RT["last_poll"] = time.time()
            now = datetime.now(timezone.utc)
            next_wait = SPEED_IDLE

            for key, src in list(DATA["sources"].items()):
                if not src.get("enabled", True):
                    continue
                if src.get("snooze_until", 0) and time.time() < src["snooze_until"]:
                    continue

                a = activity_for(key)
                elapsed = time.time() - a["last_check"]
                if elapsed < a["speed"]:
                    next_wait = min(next_wait, max(1, a["speed"] - elapsed))
                    continue
                a["last_check"] = time.time()

                try:
                    msgs = await client.get_messages(int(key), limit=20)
                except errors.FloodWaitError as e:
                    wait = min(e.seconds + 1, 900)
                    log.warning(f"⏳ FloodWait {e.seconds}ث — انتظار {wait}ث")
                    await asyncio.sleep(wait)
                    continue
                except Exception as e:
                    src["last_error"] = f"فحص: {str(e)[:80]}"
                    log.warning(f"poll {key}: {e}")
                    continue

                base = DATA["baseline"].get(key, 0)
                seen = set(DATA["seen"].get(key, []))

                fresh = []
                for m in msgs:
                    if m.action:
                        continue
                    if m.id <= base:
                        continue
                    if m.id in seen:
                        continue
                    if (now - m.date).total_seconds() < POLL_MIN_AGE:
                        continue
                    fresh.append(m)

                if msgs:
                    new_base = max(m.id for m in msgs)
                    if new_base > base:
                        DATA["baseline"][key] = new_base
                        mark_dirty()

                if not fresh:
                    update_speed(key, 0)
                    next_wait = min(next_wait, a["speed"])
                    continue

                fresh.sort(key=lambda m: m.id)
                groups = {}
                for m in fresh:
                    groups.setdefault(m.grouped_id or f"s{m.id}", []).append(m)

                log.info(f"🔍 {src.get('title', key)}: {len(fresh)} خبر جديد — "
                         f"نشر {len(groups)} دفعة")

                for g in sorted(groups.values(), key=lambda g: g[0].id):
                    await handle_group(int(key), g)
                    await asyncio.sleep(POST_DELAY)

                update_speed(key, len(fresh))
                next_wait = min(next_wait, a["speed"])

            await asyncio.sleep(max(1, next_wait))

        except Exception as e:
            log.error(f"poller: {e}", exc_info=True)
            await asyncio.sleep(10)


async def refresh_perms():
    try:
        p = await client.get_permissions(TARGET_ENT)
        RT["user_can_post"] = bool(
            getattr(TARGET_ENT, "megagroup", False)
            or p.is_creator or (p.is_admin and getattr(p, "post_messages", False))
        )
    except Exception as e:
        RT["user_can_post"] = False
        RT["last_error"] = f"فحص صلاحية الحساب: {e}"
    if bot:
        try:
            ent = await get_ent(bot, TARGET_IDENT)
            p = await bot.get_permissions(ent, await bot.get_me())
            RT["bot_can_post"] = bool(
                getattr(ent, "megagroup", False)
                or p.is_creator or (p.is_admin and getattr(p, "post_messages", False))
            )
        except Exception as e:
            RT["bot_can_post"] = False
            log.info(f"البوت ليس مشرفاً: {e}")


async def watchdog():
    prev = None
    while True:
        await asyncio.sleep(600)
        try:
            await refresh_perms()
            ok = RT["user_can_post"] or RT["bot_can_post"]
            if prev is not False and not ok:
                await notify("error", f"🚨 لا توجد صلاحية نشر في @{esc(TARGET)}")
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


async def add_source_ent(ent) -> str:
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
    DATA["sources"][key] = {
        "title": title, "username": getattr(ent, "username", None),
        "enabled": True, "snooze_until": 0,
    }
    mark_dirty()

    if bot and ADMIN_IDS:
        for admin in ADMIN_IDS:
            try:
                await bot.send_message(
                    admin,
                    f"✅ <b>مصدر جديد أُضيف</b>\n\n"
                    f"📡 <b>{esc(title)}</b>\n"
                    f"🔗 @{getattr(ent, 'username', '—')}\n"
                    f"🆔 <code>{key}</code>\n"
                    f"📊 آخر رسالة: {DATA['baseline'][key]}",
                    parse_mode="html")
            except Exception:
                pass
    return f"✅ أُضيفت: <b>{esc(title)}</b>"


async def add_source_token(token: str) -> str:
    try:
        return await add_source_ent(await resolve_and_join(token))
    except Exception as e:
        return f"❌ {esc(str(e)[:120])}"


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
            await handle_group(
                int(key),
                max(groups.values(), key=lambda g: max(x.id for x in g)),
                force=True)
    a = (st["posted"], st["skipped"], st["errors"])
    return f"✅ نُشر: {a[0]-b[0]} • ⏭ تخطي: {a[1]-b[1]} • ❌ أخطاء: {a[2]-b[2]}"


async def test_publish() -> str:
    mode, cl, ent, sent = await deliver(
        TARGET_IDENT, "<b>🧪 اختبار النشر</b> — سيُحذف تلقائياً", [])

    async def _del():
        await asyncio.sleep(8)
        try:
            await cl.delete_messages(ent, sent)
        except Exception:
            pass
    asyncio.create_task(_del())
    return f"✅ نجح الاختبار عبر {'البوت' if mode == 'bot' else 'حسابك'}"


async def republish(pub_index: int) -> str:
    """إعادة نشر خبر من `published` بفهرسه."""
    pub = DATA.get("published", [])
    if pub_index < 0 or pub_index >= len(pub):
        return "❌ الخبر غير موجود"
    p = pub[pub_index]
    text = p.get("text", "").strip()
    if not text:
        return "❌ نص فارغ"

    # إعادة بناء HTML
    html_body = esc(text)
    html_body = to_premium_emoji(html_body)
    try:
        mode, cl, ent, sent = await deliver(TARGET_IDENT, html_body, [])
        sent_msgs = sent if isinstance(sent, list) else [sent]
        msg_id = sent_msgs[0].id if sent_msgs and hasattr(sent_msgs[0], "id") else None
        # تحديث الفهرس
        p["msg_id"] = msg_id
        p["ts"] = time.time()
        mark_dirty()
        return f"✅ أُعيد النشر عبر {'البوت' if mode == 'bot' else 'حسابك'}"
    except Exception as e:
        return f"❌ {esc(str(e)[:120])}"


# ============================================================
# لوحة التحكم (نسخة 15 — موسّعة)
# ============================================================
def B(text, data):
    return Button.inline(text, data.encode())


TOGGLES = {
    "dedup": ("dedup", "منع التكرار"),
    "strip": ("strip_emoji", "حذف الإيموجي"),
    "ment": ("convert_mentions", "منشنك كرابط"),
    "links": ("hide_source_links", "إخفاء روابط المصادر"),
    "tr": ("auto_translate", "ترجمة تلقائية"),
    "fl": ("filters.lang.enabled", "فلتر اللغة"),
    "fm": ("filters.media.enabled", "فلتر الوسائط"),
    "n1": ("notifications.on_post", "عند كل نشر"),
    "n2": ("notifications.on_error", "عند خطأ"),
    "n3": ("notifications.on_blocked", "عند كلمة محظورة"),
    "n4": ("notifications.on_conn_lost", "عند انقطاع الاتصال"),
    "n5": ("notifications.on_user_msg", "عند رسالة مستخدم"),
    "ai": ("ai_enabled", "الذكاء الاصطناعي"),
    "ar": ("autoreply_enabled", "الردود التلقائية"),
    "pm": ("premium_emoji", "إيموجي بريميوم"),
    "sig": ("signature_enabled", "التوقيع الثابت"),
}


def tbtn(key, page):
    path, label = TOGGLES[key]
    return B(f"{'🟢' if dget(path) else '⚪'} {label}", f"x:{key}:{page}")


def ago(ts: float) -> str:
    if not ts:
        return "—"
    s = int(time.time() - ts)
    return f"{s}ث" if s < 60 else (f"{s // 60}د" if s < 3600 else f"{s // 3600}س")


def publish_label() -> str:
    pm = {"auto": "تلقائي", "bot": "بوت", "user": "حسابك"}[DATA.get("publish_mode", "auto")]
    cur = "البوت" if publish_order()[0] == "bot" else "حسابك"
    return f"{pm} → {cur}"


def page_main():
    s, srcs = DATA["stats"], DATA["sources"]
    on = sum(1 for v in srcs.values() if v.get("enabled", True))
    today = datetime.now(TZ).strftime("%Y-%m-%d")
    today_count = sum(1 for h in s["history"] if h["ts"].startswith(today))
    ai_st = DATA.get("ai_stats", {})
    ai_badge = "🧠" if DATA.get("ai_enabled", True) and AI_KEY else "🧊"
    t = (
        f"<b>🏠 لوحة التحكم</b>\n\n"
        f"الحالة: {'🟢 يعمل' if DATA['enabled'] else '⏸ متوقف'}\n"
        f"القناة: @{esc(TARGET)}\n"
        f"المصادر: {on}/{len(srcs)} مفعّلة\n"
        f"النشر: {publish_label()}\n"
        f"AI: {ai_badge} {'مفعل' if DATA.get('ai_enabled', True) and AI_KEY else 'معطل'}\n\n"
        f"✅ منشور: <b>{s['posted']}</b>   ⏭ متخطى: <b>{s['skipped']}</b>   "
        f"❌ أخطاء: <b>{s['errors']}</b>\n"
        f"📅 اليوم: <b>{today_count}</b> خبر\n"
        f"🧠 AI: ✏️{ai_st.get('rewrites',0)} 📝{ai_st.get('updates',0)} "
        f"🚫{ai_st.get('duplicates',0)} ⚡{ai_st.get('urgent',0)}"
    )
    return t, [
        [B("📡 المصادر", "p:src"), B("🚀 نشر آخر خبر", "a:now")],
        [B("⏸ إيقاف" if DATA["enabled"] else "▶ تشغيل", "a:power"),
         B("📜 السجل", "p:hist")],
        [B("🧠 الذكاء", "p:ai"), B("💬 الردود", "p:ar")],
        [B("📰 المنشورة", "p:pub"), B("📬 قيد الانتظار", "p:pend")],
        [B("👥 المستخدمين", "p:usr"), B("✍️ التوقيع", "p:sig")],
        [B("🎨 القالب", "p:tpl"), B("🧹 المحتوى", "p:cnt")],
        [B("🔍 الفلاتر", "p:flt"), B("🔔 الإشعارات", "p:ntf")],
        [B("⚙ الإعدادات", "p:set"), B("🩺 التشخيص", "p:diag")],
    ]


def page_src():
    rows, lines = [], []
    now = time.time()
    for i, (k, v) in enumerate(DATA["sources"].items()):
        en = v.get("enabled", True)
        ps = DATA["stats"]["per_source"].get(k, {})
        a = ACTIVITY.get(k, {"speed": SPEED_NORMAL})
        snooze = v.get("snooze_until", 0)
        status = "⏸"
        if not en:
            status = "⛔"
        elif snooze and now < snooze:
            status = "😴"
        elif en:
            status = "✅"
        line = (f"{i+1}. {status} <b>{esc(v['title'][:25])}</b> — "
                f"{ps.get('posted',0)}✅/{ps.get('errors',0)}❌")
        if snooze and now < snooze:
            remain = int(snooze - now)
            line += f"\n     😴 {remain//60}د"
        if v.get("last_error"):
            line += f"\n     ⚠ {esc(v['last_error'][:50])}"
        lines.append(line)
        rows.append([
            B(f"{'⏸' if en else '▶'} {i+1}", f"s:t:{i}"),
            B(f"😴 {i+1}", f"s:snooze:{i}"),
            B(f"🗑 {i+1}", f"s:d:{i}"),
        ])
    rows += [[B("➕ إضافة مصدر", "s:add")], [B("🔙 رجوع", "p:main")]]
    return "<b>📡 المصادر</b>\n\n" + ("\n".join(lines) or "لا توجد مصادر بعد."), rows


def page_snooze(i):
    return f"<b>😴 كتم المصدر {i+1}</b>\n\nاختر المدة:", [
        [B("⏰ ساعة", f"s:snz:1:{i}"), B("⏰ 6 ساعات", f"s:snz:6:{i}")],
        [B("⏰ يوم", f"s:snz:24:{i}"), B("🔄 إلغاء الكتم", f"s:snz:0:{i}")],
        [B("🔙 رجوع", "p:src")],
    ]


def page_tpl():
    cur = DATA.get("template")
    rows = [[B(f"{'✅' if k == cur else '▫'} {k} — {d}", f"t:{k}")]
            for k, d in TEMPLATES.items()]
    rows.append([B("🔙 رجوع", "p:main")])
    return "<b>🎨 قالب النشر</b>", rows


CONTENT = {
    "bl": ("🚫 الكلمات المحظورة", "blacklist"),
    "rep": ("🔁 الاستبدالات", "replacements"),
    "kw": ("🔆 الكلمات المميزة", "keywords_color"),
}


def item_label(kind, it):
    if kind == "bl":
        return it["word"] + (f" ← {it['replacement'][:20]}" if it.get("replacement") else "")
    return f"{it['from']} ← {it['to'] or '∅'}" if kind == "rep" else it["word"]


def page_cnt():
    rows = [[B(f"{t} ({len(DATA[f])})", f"c:list:{k}")]
            for k, (t, f) in CONTENT.items()]
    rows.append([B("🔙 رجوع", "p:main")])
    return "<b>🧹 إدارة المحتوى</b>", rows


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
        [B(f"{'✅' if 'ar' in al else '⬜'} عربي", "f:lang:ar"),
         B(f"{'✅' if 'en' in al else '⬜'} إنجليزي", "f:lang:en")],
        [tbtn("fm", "flt")],
        [B("الوضع: " + ("مع وسائط" if f["media"].get("mode") == "with" else "بدون وسائط"),
           "f:media")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_ntf():
    return "<b>🔔 الإشعارات</b>", \
        [[tbtn(k, "ntf")] for k in ("n1", "n2", "n3", "n4", "n5")] + \
        [[B("🔙 رجوع", "p:main")]]


def page_set():
    d = DATA
    t = (f"<b>⚙ الإعدادات</b>\n\n"
         f"البادئة: {esc(d['prefix'][:40]) or '—'}\n"
         f"اللاحقة: {esc(d['suffix'][:40]) or '—'}\n"
         f"تنسيق الوقت: <code>{esc(d['time_format']) or '—'}</code>\n"
         f"التوقيع: {'🟢 مفعل' if d.get('signature_enabled') else '⚪ معطل'}")
    return t, [
        [tbtn("dedup", "set"), tbtn("strip", "set")],
        [tbtn("ment", "set"), tbtn("links", "set")],
        [tbtn("tr", "set")],
        [B("✏ البادئة", "e:prefix"), B("✏ اللاحقة", "e:suffix")],
        [B("📤 طريقة النشر", "a:mode"), B("📢 قنوات البث", "p:bc")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_bc():
    bc = DATA["broadcast"]
    t = (f"<b>📢 قنوات البث</b>\n\n"
         f"إضافية: {esc(', '.join(bc['extra_channels'])) or '—'}\n"
         f"احتياطية: {esc(bc['fallback_channel']) or '—'}")
    return t, [
        [B("➕ قناة إضافية", "e:extra"), B("➕ قناة احتياطية", "e:fallback")],
        [B("🗑 مسح الكل", "a:clrbc"), B("🔙 رجوع", "p:set")],
    ]


def page_hist():
    h = DATA["stats"].get("history", [])[-15:][::-1]
    lines = [f"{it['ts'][11:16]} • <b>{esc(it['source'])}</b>\n   {esc(it['preview'])}"
             for it in h]
    return "<b>📜 آخر المنشورات</b>\n\n" + ("\n".join(lines) or "لا يوجد سجل."), \
        [[B("🔙 رجوع", "p:main")]]


def page_diag():
    r = RT
    yn = lambda v: "✅" if v else "❌"
    src_lines = []
    for key, src in list(DATA["sources"].items())[:8]:
        a = ACTIVITY.get(key, {"speed": SPEED_NORMAL})
        snooze = src.get("snooze_until", 0)
        tag = " 😴" if snooze and time.time() < snooze else ""
        src_lines.append(f"   • {esc(src.get('title', key)[:22])}{tag}: كل {a['speed']}ث")
    lines = [
        "<b>🩺 التشخيص</b>\n",
        f"الحساب: {esc(r['me'])}{' ⭐' if PREMIUM else ''}",
        f"القناة: {esc(r['target_title'] or TARGET)}",
        f"صلاحية (حسابك): {yn(r['user_can_post'])}",
        f"صلاحية (البوت): {yn(r['bot_can_post']) if bot else '—'}",
        f"النشر: {publish_label()}",
        f"⏱ آخر فحص: منذ {ago(r['last_poll'])}",
        f"⏳ التشغيل: {ago(r['started'])}",
        f"🧠 AI: {'✅' if ai_available() else '❌'} (موديل: {AI_MODEL})",
        f"🔁 فحص: 5-60ث",
        f"💾 حفظ سحابي: {'✅' if GIST_ID and GITHUB_TOKEN else '❌'}",
    ]
    if src_lines:
        lines.append("\n<b>نشاط المصادر:</b>\n" + "\n".join(src_lines))
    if not (r["user_can_post"] or r["bot_can_post"]):
        lines.append("\n🚨 لا توجد صلاحية نشر!")
    if r["last_error"]:
        lines.append(f"\nآخر خطأ:\n<code>{esc(r['last_error'][:250])}</code>")
    return "\n".join(lines), [
        [B("🔄 فحص", "a:diag"), B("🧪 اختبار", "a:test")],
        [B("🔙 رجوع", "p:main")],
    ]


# ---- جديدة ----
def page_ai():
    en = DATA.get("ai_enabled", True)
    st = DATA.get("ai_stats", {})
    t = (
        f"<b>🧠 الذكاء الاصطناعي</b>\n\n"
        f"الحالة: {'🟢 مفعل' if en and AI_KEY else '⚪ معطل'}\n"
        f"الموديل: <code>{esc(AI_MODEL)}</code>\n"
        f"المفتاح: {'✅ مضبوط' if AI_KEY else '❌ غير مضبوط'}\n"
        f"العنوان: <code>{esc(AI_URL)}</code>\n\n"
        f"<b>الإحصائيات:</b>\n"
        f"✏️ إعادة صياغة: <b>{st.get('rewrites', 0)}</b>\n"
        f"📝 تحديثات: <b>{st.get('updates', 0)}</b>\n"
        f"🚫 مكررة: <b>{st.get('duplicates', 0)}</b>\n"
        f"⚡ عاجلة: <b>{st.get('urgent', 0)}</b>\n"
        f"❌ أخطاء: <b>{st.get('errors', 0)}</b>"
    )
    return t, [
        [B("⏸ تعطيل" if en else "▶ تفعيل", "ai:toggle")],
        [B("🔑 تغيير المفتاح", "ai:key"), B("📜 السجل", "p:ailog")],
        [B("🔄 صفر الإحصائيات", "ai:reset")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_ailog():
    log_data = DATA.get("ai_log", [])[-15:][::-1]
    if not log_data:
        return "<b>📜 سجل AI</b>\n\nلا يوجد.", [[B("🔙 رجوع", "p:ai")]]
    lines = [f"<b>📜 سجل AI</b>\n"]
    for it in log_data:
        ts = it.get("ts", 0)
        tstr = datetime.fromtimestamp(ts, TZ).strftime("%H:%M:%S") if ts else "—"
        act = it.get("action", "?")
        ok = "✅" if it.get("ok") else "❌"
        dur = it.get("duration", 0)
        prev = it.get("preview", "")
        lines.append(f"{ok} {tstr} · {act} · {dur:.1f}s")
        if prev:
            lines.append(f"   <i>{esc(prev[:60])}</i>")
    return "\n".join(lines), [[B("🔙 رجوع", "p:ai")]]


def page_ar():
    en = DATA.get("autoreply_enabled", True)
    conv = DATA.get("auto_conv_msg", True)
    t = (
        f"<b>💬 الردود التلقائية</b>\n\n"
        f"الحالة: {'🟢 مفعل' if en else '⚪ معطل'}\n"
        f"حد الردود/مستخدم: <b>{AUTOREPLY_MAX}</b>\n"
        f"فترة الانتظار: <b>{AUTOREPLY_COOLDOWN // 60} دقيقة</b>\n"
        f"رسالة محادثة آلية: {'🟢 مفعل' if conv else '⚪ معطل'}\n"
        f"🧠 الرد عبر: {'AI' if ai_available() else 'Fallback'}"
    )
    return t, [
        [B("⏸ تعطيل" if en else "▶ تفعيل", "ar:toggle")],
        [B(f"رسالة آلية: {'🟢' if conv else '⚪'}", "ar:conv")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_pub():
    pub = DATA.get("published", [])[-15:][::-1]
    if not pub:
        return "<b>📰 الأخبار المنشورة</b>\n\nلا يوجد.", \
            [[B("🔙 رجوع", "p:main")]]
    lines = [f"<b>📰 آخر {len(pub)} خبر</b>\n"]
    rows = []
    for i, p in enumerate(pub):
        idx = len(DATA["published"]) - 1 - i
        s = p.get("summary") or p.get("text", "")[:80]
        topic = p.get("topic", "general")
        emoji = NEWS_EMOJI_EXTRA.get(topic, "📰")
        if p.get("urgent"):
            emoji = "🔴"
        if p.get("type") == "update":
            emoji = "✏️"
        lines.append(f"{emoji} <b>{i+1}.</b> {esc(s[:80])}")
        rows.append([B(f"🔄 إعادة {i+1}", f"pub:re:{idx}")])
    rows.append([B("🔙 رجوع", "p:main")])
    return "\n".join(lines), rows


def page_pend():
    pend = DATA.get("pending_users", {})
    active = [(uid, p) for uid, p in pend.items() if p.get("pending", True)]
    if not active:
        return "<b>📬 قيد الانتظار</b>\n\nلا يوجد.", \
            [[B("🔙 رجوع", "p:main")]]
    lines = [f"<b>📬 قيد الانتظار ({len(active)})</b>\n"]
    rows = []
    for i, (uid, p) in enumerate(active[:15]):
        name = p.get("user_name", uid)
        uname = p.get("username", "")
        rc = p.get("reply_count", 0)
        msg = p.get("last_msg", "")[:60]
        lines.append(
            f"{i+1}. <b>{esc(name)}</b> (@{esc(uname) or '—'})\n"
            f"   الردود: {rc}/{AUTOREPLY_MAX} · 💬 {esc(msg)}"
        )
        rows.append([
            B(f"✅ تم الرد {i+1}", f"pend:ok:{uid}"),
            B(f"🚫 حظر {i+1}", f"pend:ban:{uid}"),
        ])
    rows.append([B("🔙 رجوع", "p:main")])
    return "\n".join(lines), rows


def page_usr():
    blocked = DATA.get("blocked_users", [])
    pend = DATA.get("pending_users", {})
    total = len(pend)
    pend_active = sum(1 for p in pend.values() if p.get("pending"))
    t = (
        f"<b>👥 المستخدمين</b>\n\n"
        f"📊 الإجمالي: <b>{total}</b>\n"
        f"📬 قيد الانتظار: <b>{pend_active}</b>\n"
        f"🚫 محظورون: <b>{len(blocked)}</b>"
    )
    return t, [
        [B(f"🚫 المحظورين ({len(blocked)})", "p:blk")],
        [B("🔙 رجوع", "p:main")],
    ]


def page_blk():
    bl = DATA.get("blocked_users", [])
    if not bl:
        return "<b>🚫 المستخدمين المحظورين</b>\n\nلا يوجد.", \
            [[B("🔙 رجوع", "p:usr")]]
    lines = [f"<b>🚫 المحظورين ({len(bl)})</b>\n"]
    rows = []
    for i, uid in enumerate(bl[:20]):
        lines.append(f"{i+1}. <code>{uid}</code>")
        rows.append([B(f"✅ إلغاء حظر {i+1}", f"blk:un:{uid}")])
    rows.append([B("🔙 رجوع", "p:usr")])
    return "\n".join(lines), rows


def page_sig():
    en = DATA.get("signature_enabled")
    txt = DATA.get("signature_text", "")
    t = (
        f"<b>✍️ التوقيع الثابت</b>\n\n"
        f"الحالة: {'🟢 مفعل' if en else '⚪ معطل'}\n"
        f"النص:\n<blockquote>{esc(txt[:200]) or '(فارغ)'}</blockquote>\n\n"
        f"<i>يُضاف تلقائياً في نهاية كل خبر منشور.</i>"
    )
    return t, [
        [B("⏸ تعطيل" if en else "▶ تفعيل", "sig:toggle")],
        [B("✏️ تعديل النص", "sig:edit")],
        [B("🔙 رجوع", "p:main")],
    ]


PAGES = {
    "main": page_main, "src": page_src, "tpl": page_tpl, "cnt": page_cnt,
    "flt": page_flt, "ntf": page_ntf, "set": page_set, "bc": page_bc,
    "hist": page_hist, "diag": page_diag,
    "ai": page_ai, "ailog": page_ailog, "ar": page_ar, "pub": page_pub,
    "pend": page_pend, "usr": page_usr, "blk": page_blk, "sig": page_sig,
}


def render(page: str):
    if page.startswith("cl:"):
        return page_clist(page[3:])
    return PAGES.get(page, page_main)()


async def out(ev, text, btns):
    try:
        if isinstance(ev, events.CallbackQuery.Event):
            await ev.edit(text, buttons=btns, parse_mode="html", link_preview=False)
        else:
            await ev.respond(text, buttons=btns, parse_mode="html", link_preview=False)
    except errors.MessageNotModifiedError:
        pass
    except Exception as e:
        log.warning(f"عرض: {e}")


async def show(ev, page="main", notice=""):
    text, btns = render(page)
    await out(ev, f"{notice}\n\n{text}" if notice else text, btns)


PROMPTS = {
    "add_source": "📡 أرسل يوزر القناة أو رابطها (أو رابط دعوة خاص).",
    "bl_word": "🚫 أرسل الكلمة المراد حظرها.",
    "bl_repl": "أرسل نصاً بديلاً، أو <b>-</b> للمنع فقط.",
    "rep_from": "🔁 أرسل الكلمة الأصلية.",
    "rep_to": "أرسل البديلة (أو <b>-</b> للحذف).",
    "kw_word": "🔆 أرسل الكلمة للتمييز.",
    "set_prefix": "✏ أرسل البادئة أو <b>-</b> للحذف.",
    "set_suffix": "✏ أرسل اللاحقة أو <b>-</b> للحذف.",
    "add_extra": "📢 أرسل @يوزر القناة الإضافية.",
    "set_fallback": "📢 أرسل @يوزر القناة الاحتياطية.",
    "ai_key": "🔑 أرسل API Key الخاص بـ Mistral.",
    "sig_text": "✍️ أرسل نص التوقيع (يدعم HTML).",
}
EDIT_MAP = {
    "prefix": ("set_prefix", "set"), "suffix": ("set_suffix", "set"),
    "extra": ("add_extra", "bc"), "fallback": ("set_fallback", "bc"),
}


async def ask(ev, action, back, ctx=None):
    PENDING[ev.sender_id] = {"action": action, "back": back, "ctx": ctx or {}}
    await out(ev, PROMPTS[action], [[B("✖ إلغاء", "a:cancel")]])


def html_of(ev) -> str:
    return tl_html.unparse(ev.raw_text or "", ev.message.entities or []).strip()


async def handle_pending(ev, st, text):
    a, back, ctx = st["action"], st["back"], st["ctx"]
    dash = text.strip() == "-"
    if a == "add_source":
        return await show(ev, "src", await add_source_token(text))
    if a == "bl_word":
        return await ask(ev, "bl_repl", "cnt", {"word": text.strip()})
    if a == "bl_repl":
        DATA["blacklist"].append({
            "word": ctx["word"],
            "replacement": "" if dash else html_of(ev),
        })
        mark_dirty()
        return await show(ev, "cl:bl", "✅")
    if a == "rep_from":
        return await ask(ev, "rep_to", "cnt", {"from": text.strip()})
    if a == "rep_to":
        DATA["replacements"].append({
            "from": ctx["from"], "to": "" if dash else text.strip()})
        mark_dirty()
        return await show(ev, "cl:rep", "✅")
    if a == "kw_word":
        DATA["keywords_color"].append({"word": text.strip()})
        mark_dirty()
        return await show(ev, "cl:kw", "✅")
    if a in ("set_prefix", "set_suffix"):
        dset("prefix" if a == "set_prefix" else "suffix", "" if dash else html_of(ev))
        return await show(ev, "set", "✅")
    if a in ("add_extra", "set_fallback"):
        ident = text.strip().lstrip("@")
        try:
            await client.get_entity(ident)
        except Exception as e:
            return await show(ev, "bc", f"❌ {esc(str(e)[:80])}")
        if a == "add_extra":
            DATA["broadcast"]["extra_channels"].append(ident)
        else:
            DATA["broadcast"]["fallback_channel"] = ident
        mark_dirty()
        return await show(ev, "bc", "✅")
    if a == "ai_key":
        global AI_KEY
        AI_KEY = text.strip()
        log.info("🔑 API Key updated from panel")
        return await show(ev, "ai", "✅ تم الحفظ (بالذاكرة فقط)")
    if a == "sig_text":
        dset("signature_text", html_of(ev))
        return await show(ev, "sig", "✅")
    return await show(ev, back)


async def do_action(ev, act):
    if act == "power":
        DATA["enabled"] = not DATA["enabled"]
        mark_dirty()
        return await show(ev, "main")
    if act == "now":
        await out(ev, "⏳ جارٍ النشر...", None)
        return await show(ev, "main", await publish_latest_now())
    if act == "test":
        await out(ev, "⏳ اختبار...", None)
        try:
            msg = await test_publish()
        except Exception as e:
            msg = f"❌ {esc(type(e).__name__)}: {esc(str(e)[:150])}"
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
        if p[1] == "snooze":
            return await out(ev, *page_snooze(int(p[2])))
        if p[1] == "snz":
            hours = int(p[2])
            i = int(p[3])
            if not 0 <= i < len(keys):
                return await show(ev, "src")
            key = keys[i]
            if hours == 0:
                DATA["sources"][key]["snooze_until"] = 0
                msg = "🔄 أُلغي الكتم"
            else:
                DATA["sources"][key]["snooze_until"] = time.time() + hours * 3600
                msg = f"😴 كُتم {hours} ساعة"
            mark_dirty()
            return await show(ev, "src", msg)
        i = int(p[2])
        if not 0 <= i < len(keys):
            return await show(ev, "src")
        key = keys[i]
        if p[1] == "t":
            DATA["sources"][key]["enabled"] = not DATA["sources"][key].get("enabled", True)
            mark_dirty()
            return await show(ev, "src")
        if p[1] == "d":
            return await out(ev,
                             f"حذف <b>{esc(DATA['sources'][key]['title'])}</b>؟",
                             [[B("✅ نعم", f"s:dd:{i}"), B("إلغاء", "p:src")]])
        if p[1] == "dd":
            for f in ("sources", "baseline", "seen"):
                DATA[f].pop(key, None)
            ACTIVITY.pop(key, None)
            mark_dirty()
            return await show(ev, "src", "🗑 حُذف")
    if k == "t" and p[1] in TEMPLATES:
        DATA["template"] = p[1]
        mark_dirty()
        return await show(ev, "tpl")
    if k == "c":
        if p[1] == "list":
            return await show(ev, f"cl:{p[2]}")
        if p[1] == "add":
            return await ask(
                ev,
                {"bl": "bl_word", "rep": "rep_from", "kw": "kw_word"}[p[2]],
                f"cl:{p[2]}",
            )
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
    # ---- جديدة ----
    if k == "ai":
        if p[1] == "toggle":
            DATA["ai_enabled"] = not DATA.get("ai_enabled", True)
            mark_dirty()
            return await show(ev, "ai")
        if p[1] == "key":
            return await ask(ev, "ai_key", "ai")
        if p[1] == "reset":
            DATA["ai_stats"] = {"rewrites": 0, "updates": 0, "duplicates": 0,
                                "urgent": 0, "errors": 0, "skipped": 0}
            mark_dirty()
            return await show(ev, "ai", "✅ تم التصفير")
    if k == "ar":
        if p[1] == "toggle":
            DATA["autoreply_enabled"] = not DATA.get("autoreply_enabled", True)
            mark_dirty()
            return await show(ev, "ar")
        if p[1] == "conv":
            DATA["auto_conv_msg"] = not DATA.get("auto_conv_msg", True)
            mark_dirty()
            return await show(ev, "ar")
    if k == "sig":
        if p[1] == "toggle":
            DATA["signature_enabled"] = not DATA.get("signature_enabled")
            mark_dirty()
            return await show(ev, "sig")
        if p[1] == "edit":
            return await ask(ev, "sig_text", "sig")
    if k == "pub":
        if p[1] == "re":
            idx = int(p[2])
            msg = await republish(idx)
            return await show(ev, "pub", msg)
    if k == "pend":
        if p[1] == "ok":
            uid = p[2]
            p = DATA["pending_users"].get(uid)
            if p:
                p["pending"] = False
                p["owner_replied"] = True
                p["reply_count"] = 0
                mark_dirty()
            return await show(ev, "pend", "✅ تم")
        if p[1] == "ban":
            uid = p[2]
            if uid not in DATA["blocked_users"]:
                DATA["blocked_users"].append(uid)
            p = DATA["pending_users"].get(uid)
            if p:
                p["pending"] = False
            mark_dirty()
            return await show(ev, "pend", "🚫 حُظر")
    if k == "blk":
        if p[1] == "un":
            uid = p[2]
            if uid in DATA["blocked_users"]:
                DATA["blocked_users"].remove(uid)
                mark_dirty()
            return await show(ev, "blk")
    if k == "usr":
        pass  # معالج عبر p:usr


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
            await show(ev, "main", f"❌ {esc(str(e)[:120])}")
        except Exception:
            pass


# ============================================================
# /add
# ============================================================
async def cmd_add(ev):
    if ev.sender_id not in ADMIN_IDS:
        return
    text = (ev.raw_text or "").strip()
    parts = text.split(None, 1)
    if len(parts) < 2:
        return await ev.respond(
            "📡 <b>إضافة مصدر</b>\n\n"
            "1) <code>/add @username</code>\n"
            "2) <code>/add https://t.me/xxx</code>\n"
            "3) أعد توجيه رسالة من القناة إلى هنا.",
            parse_mode="html")
    msg = await add_source_token(parts[1])
    await ev.respond(msg, parse_mode="html")


async def cmd_add_forward(ev):
    if ev.sender_id not in ADMIN_IDS:
        return
    fwd = ev.message.fwd_from
    if not fwd:
        return
    try:
        ent = await client.get_entity(fwd.from_id or fwd.channel_id)
        if not ent:
            return await ev.respond("❌ تعذّر التعرف على القناة.", parse_mode="html")
        msg = await add_source_ent(ent)
        await ev.respond(msg, parse_mode="html")
    except Exception as e:
        await ev.respond(f"❌ {esc(str(e)[:150])}", parse_mode="html")


async def cmd_userlist(ev):
    """قائمة المستخدمين."""
    if ev.sender_id not in ADMIN_IDS:
        return
    pend = DATA.get("pending_users", {})
    if not pend:
        return await ev.respond("👥 لا يوجد مستخدمون.", parse_mode="html")
    lines = [f"<b>👥 المستخدمين ({len(pend)})</b>\n"]
    for uid, p in list(pend.items())[:30]:
        lines.append(
            f"• <b>{esc(p.get('user_name', uid))}</b> "
            f"(@{esc(p.get('username', '')) or '—'}) — "
            f"ردود: {p.get('reply_count', 0)} "
            f"{'⏳' if p.get('pending') else '✅'}")
    await ev.respond("\n".join(lines), parse_mode="html")


async def on_admin_msg(ev):
    if ev.sender_id not in ADMIN_IDS:
        return
    text = (ev.raw_text or "").strip()
    if text.startswith("/add"):
        return await cmd_add(ev)
    if text.startswith("/users"):
        return await cmd_userlist(ev)
    if text.startswith("/help"):
        return await ev.respond(
            "📖 <b>الأوامر</b>\n\n"
            "/add @user — إضافة مصدر\n"
            "/users — قائمة المستخدمين\n"
            "/help — هذه القائمة",
            parse_mode="html")
    if ev.message.fwd_from:
        return await cmd_add_forward(ev)
    st = PENDING.pop(ev.sender_id, None)
    if text.startswith("/"):
        return await show(ev, "main")
    if st:
        return await handle_pending(ev, st, text)
    await show(ev, "main")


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
    return TelegramClient(
        session, API_ID, API_HASH,
        connection_retries=-1, retry_delay=3,
        auto_reconnect=True, request_retries=5,
        flood_sleep_threshold=60,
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
        log.error("❌ API_ID / API_HASH / SESSION_STRING ناقصة.")
        return
    if not ADMIN_IDS:
        log.warning("⚠️ ADMIN_IDS فارغة.")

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
        log.info(f"✅ القناة: {RT['target_title']}")
    except Exception as e:
        log.error(f"❌ لا يمكن الوصول إلى {TARGET}: {e}")
        return

    client.add_event_handler(on_new, events.NewMessage())
    client.add_event_handler(on_album, events.Album())

    if BOT_TOKEN:
        try:
            bot = make_client(StringSession())
            await bot.start(bot_token=BOT_TOKEN)
            if ADMIN_IDS:
                bot.add_event_handler(
                    on_admin_msg,
                    events.NewMessage(
                        func=lambda e: e.is_private and e.sender_id in ADMIN_IDS))
                bot.add_event_handler(
                    on_user_private_message,
                    events.NewMessage(
                        func=lambda e: e.is_private and e.sender_id not in ADMIN_IDS))
                bot.add_event_handler(on_cb, events.CallbackQuery())
            log.info("✅ البوت يعمل")
        except Exception as e:
            log.error(f"البوت فشل: {e}")
            bot = None

    await refresh_perms()
    log.info(f"صلاحية النشر — الحساب: {RT['user_can_post']} | "
             f"البوت: {RT['bot_can_post']}")
    if not (RT["user_can_post"] or RT["bot_can_post"]):
        log.error(f"❌ لا توجد صلاحية نشر في {TARGET}!")

    log.info(f"🧠 AI: {'✅' if ai_available() else '❌'} "
             f"(model={AI_MODEL}, key={'ok' if AI_KEY else 'missing'})")
    log.info(f"✍️ التوقيع: {'مفعل' if DATA.get('signature_enabled') else 'معطل'}")
    log.info(f"💬 الردود التلقائية: "
             f"{'مفعلة' if DATA.get('autoreply_enabled') else 'معطلة'}")

    asyncio.create_task(saver_loop())
    asyncio.create_task(cleanup_loop())
    asyncio.create_task(poller())
    asyncio.create_task(watchdog())

    log.info(f"🚀 يعمل 24/7 — المصادر: {len(DATA['sources'])} → {TARGET}")
    log.info(f"   فحص 5-60ث | بلا حدود | تأخير {POST_DELAY}ث")
    try:
        await client.run_until_disconnected()
    finally:
        await flush()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "login":
        asyncio.run(login_mode())
    else:
        asyncio.run(main())
