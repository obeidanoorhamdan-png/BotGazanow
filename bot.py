# -*- coding: utf-8 -*-
"""
بوت نشر الأخبار لحظة بلحظة - الإصدار 7.0 (Userbot / Telethon)

- يعمل على حسابك الشخصي ويتابع أي قناة أنت مشترك فيها (أو ينضم لها تلقائياً)
- ينسخ الخبر (نص/صور/فيديو/ملفات/ألبومات) وينشره في قناتك بدون "تم التحويل من"
- يحذف كل الروابط واليوزرات والأسطر الدعائية، ويضيف توقيع قناتك
- إضافة المصادر: بإرسال اليوزر/الرابط، أو بإعادة توجيه رسالة من القناة
- مراقبة مزدوجة: أحداث لحظية + فحص دوري احتياطي (لا يضيع أي خبر)
- منع التكرار، إعادة محاولة تلقائية، التعامل مع FloodWait
- حفظ دائم اختياري عبر GitHub Gist (مهم للاستضافات المجانية)

الاستخدام:
  python bot.py login   -> لتوليد SESSION_STRING (مرة واحدة)
  python bot.py         -> للتشغيل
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
from io import BytesIO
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
API_ID = int(os.getenv("API_ID", "") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
SESSION_STRING = os.getenv("SESSION_STRING", "").strip()
TARGET = os.getenv("TARGET_CHANNEL", "Journalist_Gazan").strip().lstrip("@")
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()          # اختياري: بوت للتحكم
ADMIN_ID = int(os.getenv("ADMIN_ID", "5152475824") or 0)  # أدمن البوت الاختياري
GIST_ID = os.getenv("GIST_ID", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
PORT = int(os.getenv("PORT", "10000"))

POLL_SECONDS = 30          # الفحص الاحتياطي
POLL_MIN_AGE = 20          # لا يلمس الفحص الاحتياطي الرسائل الأحدث من هذا (تعطى الأولوية للأحداث)
MAX_AGE_MIN = 30           # لا ينشر رسائل أقدم من هذا (بعد انقطاع مثلاً)
DATA_FILE = Path("data.json")

logging.basicConfig(
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    level=logging.INFO,
    handlers=[logging.StreamHandler()],
)
logging.getLogger("telethon").setLevel(logging.WARNING)
log = logging.getLogger("NewsBot")

# ============================================================
# الحالة
# ============================================================
DEFAULT = {
    "sources": {},                       # {peer_id: {"title":..., "username":...}}
    "baseline": {},                      # {peer_id: آخر رسالة وقت الإضافة}
    "seen": {},                          # {peer_id: [ids]}
    "signature": f"📢 @{TARGET}",
    "append_signature": True,
    "blacklist": [],
    "enabled": True,
    "dedup": True,
    "stats": {"posted": 0, "skipped": 0, "errors": 0, "since": datetime.now().isoformat()},
}
DATA: dict = {}
DIRTY = False
LOCK = asyncio.Lock() if False else None  # يُنشأ داخل main
client: TelegramClient = None
bot: TelegramClient = None
TARGET_ENT = None
PREMIUM = False
RECENT_HASHES: dict = {}  # hash -> timestamp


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
    r"(اشترك|إشترك|اشتراك|تابعنا|تابعونا|انضم|انضموا|للانضمام|قناتنا|قناة|رابط|للمزيد|"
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
    if len(t) < 30:
        return None
    return hashlib.md5(t.encode("utf-8")).hexdigest()


# ============================================================
# الإرسال
# ============================================================
async def safe(fn, tries=4):
    for i in range(tries):
        try:
            return await fn()
        except errors.FloodWaitError as e:
            log.warning(f"FloodWait {e.seconds}s")
            await asyncio.sleep(e.seconds + 1)
        except (ConnectionError, asyncio.TimeoutError) as e:
            log.warning(f"اتصال: {e}")
            await asyncio.sleep(3)
    return await fn()


async def send_text(html_text):
    return await safe(lambda: client.send_message(
        TARGET_ENT, html_text[:4096], parse_mode="html", link_preview=False))


async def send_media(msgs, caption_html):
    files = msgs if len(msgs) > 1 else msgs[0]
    caps = [caption_html] + [""] * (len(msgs) - 1) if len(msgs) > 1 else caption_html
    try:
        await safe(lambda: client.send_file(TARGET_ENT, files, caption=caps, parse_mode="html"))
    except Exception as e:
        log.warning(f"إرسال مباشر فشل ({e}) → رفع يدوي")
        blobs = []
        for m in msgs:
            b = BytesIO()
            await client.download_media(m, file=b)
            b.seek(0)
            ext = m.file.ext if m.file and m.file.ext else ""
            b.name = (m.file.name if m.file and m.file.name else f"file{ext}")
            blobs.append(b)
        single = len(blobs) == 1
        await safe(lambda: client.send_file(
            TARGET_ENT, blobs if not single else blobs[0], caption=caps, parse_mode="html",
            voice_note=bool(msgs[0].voice) if single else False,
            video_note=bool(msgs[0].video_note) if single else False,
            supports_streaming=True))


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

    media_msgs = [
        m for m in msgs
        if m.media and not isinstance(m.media, (types.MessageMediaWebPage,
                                                types.MessageMediaPoll,
                                                types.MessageMediaUnsupported))
    ]
    if not html_text and not media_msgs:
        return

    plain = tl_html.parse(html_text)[0] if html_text else ""

    if DATA["dedup"] and not media_msgs or (DATA["dedup"] and plain):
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

    sig = DATA["signature"] if DATA["append_signature"] else ""
    final = (html_text + ("\n\n" + sig if sig else "")).strip() if html_text else sig

    limit = 4096 if PREMIUM else 1024
    if media_msgs:
        plain_len = len(tl_html.parse(final)[0]) if final else 0
        if plain_len <= limit:
            await send_media(media_msgs, final)
        else:
            await send_media(media_msgs, "")
            await send_text(final)
    else:
        await send_text(final)

    DATA["stats"]["posted"] += 1
    mark_dirty()
    src = DATA["sources"].get(str(chat_id), {}).get("title", chat_id)
    log.info(f"✅ نُشر من: {src}")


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
        if len(seen) > 500:
            del seen[: len(seen) - 500]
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
    """فحص احتياطي: يلتقط أي رسالة فاتتها الأحداث."""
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
# إدارة المصادر والأوامر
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
    DATA["sources"][key] = {"title": title, "username": getattr(ent, "username", None)}
    mark_dirty()
    return f"✅ أُضيفت: <b>{pyhtml.escape(title)}</b>"


HELP = (
    "📖 <b>الأوامر</b>\n\n"
    "• أرسل يوزر/رابط قناة بعد <code>/add</code> (يمكن عدة قنوات)\n"
    "• أو <b>أعد توجيه</b> أي رسالة من القناة إلى هنا\n"
    "• <code>/remove 2</code> أو <code>/remove @user</code>\n"
    "• <code>/list</code> قائمة المصادر\n"
    "• <code>/status</code> الحالة والإحصائيات\n"
    "• <code>/pause</code> / <code>/resume</code> إيقاف/تشغيل\n"
    "• <code>/sig نص</code> تغيير التوقيع | <code>/sigoff</code> | <code>/sigon</code>\n"
    "• <code>/block كلمة</code> | <code>/unblock كلمة</code> | <code>/blocks</code>\n"
    "• <code>/dedup on|off</code> منع تكرار الأخبار\n"
    "• <code>/test</code> نشر رسالة تجريبية"
)


async def admin_handler(ev):
    r = lambda t: ev.reply(t, parse_mode="html", link_preview=False)
    text = (ev.raw_text or "").strip()
    fw = ev.message.fwd_from

    # --- إضافة عبر إعادة التوجيه ---
    if fw and fw.from_id and isinstance(fw.from_id, types.PeerChannel):
        try:
            ent = await ev.client.get_entity(fw.from_id)
            if ev.client is bot:
                if not getattr(ent, "username", None):
                    return await r("❌ القناة بلا يوزر. أعد التوجيه في <b>الرسائل المحفوظة</b> بحسابك.")
                ent = await resolve_and_join(ent.username)
            else:
                ent = await resolve_and_join(f"@{ent.username}") if getattr(ent, "username", None) else ent
            return await r(await add_source(ent))
        except Exception as e:
            return await r(f"❌ تعذّرت الإضافة: {pyhtml.escape(str(e))}")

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
                res.append(f"❌ {pyhtml.escape(t)}: {pyhtml.escape(str(e))[:80]}")
        return await r("\n".join(res))

    if cmd == "/list":
        if not DATA["sources"]:
            return await r("لا توجد مصادر بعد.")
        lines = []
        for i, (k, v) in enumerate(DATA["sources"].items(), 1):
            u = f"@{v['username']}" if v.get("username") else "(خاصة)"
            lines.append(f"{i}. {pyhtml.escape(v['title'])} {u}")
        return await r("📡 <b>المصادر</b>\n\n" + "\n".join(lines))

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
            return await r("❌ لم أجد المصدر")
        v = DATA["sources"].pop(target_key)
        DATA["baseline"].pop(target_key, None)
        DATA["seen"].pop(target_key, None)
        mark_dirty()
        return await r(f"🗑️ حُذف: {pyhtml.escape(v['title'])}")

    if cmd == "/status":
        s = DATA["stats"]
        perm = "؟"
        try:
            p = await client.get_permissions(TARGET_ENT)
            perm = "✅ يملك صلاحية النشر" if (p.is_creator or (p.is_admin and p.post_messages)) else "❌ لا يملك صلاحية النشر"
        except Exception as e:
            perm = f"❌ {pyhtml.escape(str(e))[:60]}"
        return await r(
            "📊 <b>الحالة</b>\n\n"
            f"🟢 التشغيل: {'مفعّل' if DATA['enabled'] else 'متوقف'}\n"
            f"📡 المصادر: {len(DATA['sources'])}\n"
            f"📢 القناة: @{TARGET} — {perm}\n"
            f"✅ منشور: {s['posted']} | ⏭️ متخطى: {s['skipped']} | ⚠️ أخطاء: {s['errors']}\n"
            f"✍️ التوقيع: {'مفعّل' if DATA['append_signature'] else 'معطّل'}\n"
            f"♻️ منع التكرار: {'نعم' if DATA['dedup'] else 'لا'}\n"
            f"💾 Gist: {'نعم' if (GIST_ID and GITHUB_TOKEN) else 'لا'}"
        )

    if cmd == "/pause":
        DATA["enabled"] = False; mark_dirty()
        return await r("⏸️ تم الإيقاف")
    if cmd == "/resume":
        DATA["enabled"] = True; mark_dirty()
        return await r("▶️ تم التشغيل")
    if cmd == "/sig":
        if not arg:
            return await r("اكتب: <code>/sig 📢 @Journalist_Gazan</code>")
        DATA["signature"] = arg; mark_dirty()
        return await r("✅ تم تغيير التوقيع")
    if cmd == "/sigoff":
        DATA["append_signature"] = False; mark_dirty()
        return await r("✅ التوقيع معطّل")
    if cmd == "/sigon":
        DATA["append_signature"] = True; mark_dirty()
        return await r("✅ التوقيع مفعّل")
    if cmd == "/block":
        w = arg.lower()
        if w and w not in DATA["blacklist"]:
            DATA["blacklist"].append(w); mark_dirty()
        return await r(f"⛔ أُضيفت: {pyhtml.escape(w)}")
    if cmd == "/unblock":
        w = arg.lower()
        if w in DATA["blacklist"]:
            DATA["blacklist"].remove(w); mark_dirty()
        return await r("✅ تم")
    if cmd == "/blocks":
        return await r("⛔ " + (", ".join(DATA["blacklist"]) or "لا توجد كلمات"))
    if cmd == "/dedup":
        DATA["dedup"] = arg.lower() != "off"; mark_dirty()
        return await r(f"♻️ منع التكرار: {'نعم' if DATA['dedup'] else 'لا'}")
    if cmd == "/test":
        try:
            await send_text("✅ رسالة تجريبية من البوت\n\n" + DATA["signature"])
            return await r("✅ نُشرت الرسالة التجريبية")
        except Exception as e:
            return await r(f"❌ فشل: {pyhtml.escape(str(e))}")


# ============================================================
# خادم Ping (للاستضافات المجانية)
# ============================================================
async def start_ping_server():
    async def alive(_):
        return web.Response(text="Bot is alive!")
    app = web.Application()
    app.router.add_get("/", alive)
    app.router.add_head("/", alive)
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
        print("ضع API_ID و API_HASH في متغيرات البيئة أولاً (من my.telegram.org)")
        return
    c = TelegramClient(StringSession(), API_ID, API_HASH)
    await c.start()
    print("\n===== SESSION_STRING (احفظه سرّياً ولا تشاركه مع أحد) =====\n")
    print(c.session.save())
    print("\n===========================================================")
    await c.disconnect()


async def main():
    global client, bot, TARGET_ENT, PREMIUM, DATA, LOCK
    LOCK = asyncio.Lock()

    if not (API_ID and API_HASH and SESSION_STRING):
        log.error("❌ API_ID / API_HASH / SESSION_STRING ناقصة. شغّل: python bot.py login")
        return

    DATA = load_local()
    remote = await gist_load()
    if remote:
        DATA.update(remote)
        log.info("✅ تم تحميل البيانات من Gist")

    await start_ping_server()

    client = make_client(StringSession(SESSION_STRING))
    await client.start()
    me = await client.get_me()
    PREMIUM = bool(getattr(me, "premium", False))
    log.info(f"✅ الحساب: {me.first_name} (premium={PREMIUM})")

    await client.get_dialogs()  # لملء الكاش وضمان استقبال أحداث القنوات

    try:
        TARGET_ENT = await client.get_entity(TARGET)
    except Exception as e:
        log.error(f"❌ لا يمكن الوصول إلى @{TARGET}: {e}")
        return

    client.add_event_handler(on_new, events.NewMessage())
    client.add_event_handler(on_album, events.Album())
    # التحكم عبر "الرسائل المحفوظة"
    client.add_event_handler(admin_handler, events.NewMessage(chats="me"))

    # التحكم عبر بوت (اختياري)
    if BOT_TOKEN:
        try:
            bot = make_client(StringSession())
            await bot.start(bot_token=BOT_TOKEN)
            bot.add_event_handler(
                admin_handler,
                events.NewMessage(from_users=ADMIN_ID, func=lambda e: e.is_private),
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
