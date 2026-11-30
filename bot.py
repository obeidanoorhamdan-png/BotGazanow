# -*- coding: utf-8 -*-
"""
بوت تلجرام احترافي لنشر الرسائل في قنوات متعددة
الإصدار: 6.0 FINAL
- محصّن ضد NoneType errors
- قناة أساسية مثبتة لا تُحذف
- حفظ دائم عبر GitHub Gist (اختياري)
- فحص تلقائي للقنوات
- تشخيص أخطاء بالعربية
- error handler شامل
- متوافق مع Python 3.13/3.14 + PTB 21.10
"""

import os
import re
import json
import time
import asyncio
import logging
from datetime import datetime
from pathlib import Path
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from multiprocessing import Process

import aiohttp

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)
from telegram.constants import ParseMode

# ============================================================
# ============ الإعدادات ============
# ============================================================
BOT_TOKEN   = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID    = int(os.getenv("ADMIN_ID", "5152475824"))
MY_CHANNEL  = os.getenv("MY_CHANNEL", "Journalist_Gazan").strip()
GIST_ID     = os.getenv("GIST_ID", "").strip()
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()

DATA_FILE   = Path("data.json")
LOG_FILE    = Path("bot.log")
MAX_RETRIES = 3
DELAY_BETWEEN = 0.5
RATE_LIMIT_SECONDS = 2

# ============================================================
# ============ السجلات ============
# ============================================================
logging.basicConfig(
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    level=logging.INFO,
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logger = logging.getLogger("ForwardBot")

# ============================================================
# ============ البيانات ============
# ============================================================
DEFAULT_DATA = {
    "channels": [MY_CHANNEL],
    "forced_channels": [],
    "admins": [ADMIN_ID],
    "last_message": None,
    "watermark": f"@{MY_CHANNEL}",
    "enabled": True,
    "auto_replace_links": True,
    "auto_replace_usernames": True,
    "append_watermark": True,
    "signature": f"\n\n📌 @{MY_CHANNEL}",
    "delay_between_channels": 0.5,
    "stats": {
        "total_posts": 0,
        "success": 0,
        "failed": 0,
        "started_at": datetime.now().isoformat()
    },
    "blacklist_words": [],
    "auto_delete_after": 0,
    "log_channel": None,
}

# ============================================================
# ============ GitHub Gist ============
# ============================================================
async def load_data_from_gist():
    if not GIST_ID or not GITHUB_TOKEN:
        return None
    try:
        url = f"https://api.github.com/gists/{GIST_ID}"
        headers = {"Authorization": f"token {GITHUB_TOKEN}"}
        async with aiohttp.ClientSession() as session:
            async with session.get(url, headers=headers, timeout=10) as r:
                if r.status == 200:
                    gist = await r.json()
                    if "data.json" in gist.get("files", {}):
                        content = gist["files"]["data.json"]["content"]
                        return json.loads(content)
    except Exception as e:
        logger.error(f"فشل تحميل Gist: {e}")
    return None

async def save_data_to_gist(data: dict):
    if not GIST_ID or not GITHUB_TOKEN:
        return
    try:
        url = f"https://api.github.com/gists/{GIST_ID}"
        headers = {
            "Authorization": f"token {GITHUB_TOKEN}",
            "Accept": "application/vnd.github.v3+json"
        }
        payload = {
            "files": {
                "data.json": {
                    "content": json.dumps(data, ensure_ascii=False, indent=2)
                }
            }
        }
        async with aiohttp.ClientSession() as session:
            async with session.patch(url, headers=headers, json=payload, timeout=10) as r:
                if r.status != 200:
                    logger.error(f"فشل حفظ Gist: {r.status}")
    except Exception as e:
        logger.error(f"فشل حفظ Gist: {e}")

# ============================================================
# ============ إدارة البيانات ============
# ============================================================
def load_data() -> dict:
    data = json.loads(json.dumps(DEFAULT_DATA))
    if DATA_FILE.exists():
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                for k, v in saved.items():
                    data[k] = v
        except Exception as e:
            logger.error(f"خطأ في قراءة البيانات: {e}")
    
    if MY_CHANNEL not in data["channels"]:
        data["channels"].insert(0, MY_CHANNEL)
    
    for k, v in DEFAULT_DATA.items():
        data.setdefault(k, v)
    
    return data

def save_data(data: dict, sync_gist: bool = False):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"خطأ في الحفظ المحلي: {e}")
    
    if sync_gist and GIST_ID and GITHUB_TOKEN:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(save_data_to_gist(data))
        except:
            pass

# ============================================================
# ============ مساعدات ============
# ============================================================
def is_admin(user_id: int, data: dict) -> bool:
    return user_id in data.get("admins", [ADMIN_ID])

def clean_username(u: str) -> str:
    if not u: return ""
    u = u.strip()
    u = re.sub(r"https?://t\.me/", "", u)
    u = u.replace("@", "")
    return u.split("/")[0].split("?")[0]

def replace_links(text: str, data: dict) -> str:
    if not text:
        return text
    wm = data.get("watermark", f"@{MY_CHANNEL}")
    wm_user = wm if wm.startswith("@") else f"@{wm}"
    
    if data.get("auto_replace_links", True):
        text = re.sub(r"https?://t\.me/[^\s]+", f"https://t.me/{MY_CHANNEL}", text)
    
    if data.get("auto_replace_usernames", True):
        def repl(m):
            uname = m.group(0)
            if MY_CHANNEL.lower() in uname.lower():
                return uname
            return wm_user
        text = re.sub(r"@[A-Za-z0-9_]{4,32}", repl, text)
    
    return text

def add_signature(text: str, data: dict) -> str:
    if not data.get("append_watermark", True):
        return text
    sig = data.get("signature", f"\n\n📌 @{MY_CHANNEL}")
    if sig.strip() not in (text or ""):
        text = (text or "") + sig
    return text

def format_number(n: int) -> str:
    return f"{n:,}"

def time_ago(iso_str: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_str)
        diff = datetime.now() - dt
        if diff.days > 0: return f"منذ {diff.days} يوم"
        if diff.seconds > 3600: return f"منذ {diff.seconds // 3600} ساعة"
        if diff.seconds > 60: return f"منذ {diff.seconds // 60} دقيقة"
        return "الآن"
    except:
        return "غير معروف"

def analyze_error(error: str) -> str:
    e = error.lower()
    if "chat not found" in e:
        return "القناة غير موجودة أو اليوزر خاطئ"
    if "not enough rights" in e or "have no rights" in e:
        return "البوت ليس لديه صلاحية النشر (اجعله أدمن + Post Messages)"
    if "bot is not a member" in e:
        return "البوت ليس عضواً في القناة (أضفه أدمن)"
    if "chat_write_forbidden" in e:
        return "الكتابة ممنوعة في القناة"
    if "too many requests" in e or "flood" in e:
        return "تجاوزت الحد (flood) - زد التأخير"
    if "message is too long" in e:
        return "الرسالة طويلة جداً"
    if "channel_private" in e:
        return "القناة خاصة"
    if "forbidden" in e:
        return "ممنوع - تحقق من الصلاحيات"
    if "user is deactivated" in e:
        return "الحساب معطل"
    return error[:100] if error else "خطأ غير معروف"

user_last_action = defaultdict(float)

def rate_limited(user_id: int) -> bool:
    now = time.time()
    if now - user_last_action[user_id] < RATE_LIMIT_SECONDS:
        return True
    user_last_action[user_id] = now
    return False

# ============================================================
# ============ الاشتراك الإجباري ============
# ============================================================
async def check_subscription(user_id: int, context: ContextTypes.DEFAULT_TYPE):
    data = load_data()
    for ch in data.get("forced_channels", []):
        try:
            member = await context.bot.get_chat_member(f"@{ch}", user_id)
            if member.status in ("left", "kicked"):
                return False, ch
        except Exception as e:
            logger.warning(f"فشل فحص @{ch}: {e}")
            continue
    return True, None

# ============================================================
# ============ فحص القنوات ============
# ============================================================
async def check_all_channels(context, data: dict):
    results = []
    bot_id = context.bot.id
    
    for ch in data.get("channels", []):
        try:
            chat = await context.bot.get_chat(f"@{ch}")
            member = await context.bot.get_chat_member(f"@{ch}", bot_id)
            
            if member.status not in ("administrator", "creator"):
                results.append(f"⚠️ @{ch} — البوت ليس أدمن")
                continue
            
            can_post = getattr(member, "can_post_messages", None)
            if can_post is False:
                results.append(f"⚠️ @{ch} — لا يملك صلاحية النشر")
                continue
            
            results.append(f"✅ @{ch} — {chat.title}")
        except Exception as e:
            results.append(f"❌ @{ch} — {analyze_error(str(e))}")
    
    return results

# ============================================================
# ============ النشر ============
# ============================================================
async def publish_to_all(context, msg: dict, data: dict, exclude=None):
    ok, fail = 0, 0
    errors = []
    exclude = exclude or []
    delay = data.get("delay_between_channels", DELAY_BETWEEN)
    
    if not data.get("channels"):
        return 0, 0, ["⚠️ لا توجد قنوات مضافة"]
    
    if MY_CHANNEL not in data["channels"]:
        data["channels"].insert(0, MY_CHANNEL)
    
    for ch in data.get("channels", []):
        if ch in exclude:
            continue
        target = f"@{ch}"
        attempt = 0
        channel_ok = False
        last_error = ""
        
        while attempt < MAX_RETRIES:
            try:
                if msg.get("photo"):
                    sent = await context.bot.send_photo(
                        target, msg["photo"],
                        caption=msg.get("caption") or msg.get("text"),
                        parse_mode=ParseMode.HTML
                    )
                elif msg.get("video"):
                    sent = await context.bot.send_video(
                        target, msg["video"],
                        caption=msg.get("caption") or msg.get("text"),
                        parse_mode=ParseMode.HTML
                    )
                elif msg.get("document"):
                    sent = await context.bot.send_document(
                        target, msg["document"],
                        caption=msg.get("caption") or msg.get("text"),
                        parse_mode=ParseMode.HTML
                    )
                elif msg.get("audio"):
                    sent = await context.bot.send_audio(
                        target, msg["audio"],
                        caption=msg.get("caption") or msg.get("text"),
                        parse_mode=ParseMode.HTML
                    )
                else:
                    sent = await context.bot.send_message(
                        target, msg.get("text", ""),
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=False
                    )
                ok += 1
                channel_ok = True
                logger.info(f"✅ نجح النشر في @{ch}")
                
                if data.get("auto_delete_after", 0) > 0:
                    asyncio.create_task(auto_delete(context, target, sent.message_id, data["auto_delete_after"]))
                break
            except Exception as e:
                attempt += 1
                last_error = str(e)
                logger.error(f"[{attempt}/{MAX_RETRIES}] @{ch}: {e}")
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(1.5)
        
        if not channel_ok:
            fail += 1
            reason = analyze_error(last_error)
            errors.append(f"❌ @{ch}: {reason}")
        
        await asyncio.sleep(delay)
    
    data["stats"]["success"] += ok
    data["stats"]["failed"] += fail
    save_data(data, sync_gist=True)
    return ok, fail, errors

async def auto_delete(context, chat, message_id, seconds):
    await asyncio.sleep(seconds)
    try:
        await context.bot.delete_message(chat, message_id)
    except:
        pass

# ============================================================
# ============ لوحة التحكم ============
# ============================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    
    data = load_data()
    
    ok, ch = await check_subscription(user.id, context)
    if not ok:
        kb = [[InlineKeyboardButton("📢 اشترك بالقناة", url=f"https://t.me/{ch}")],
              [InlineKeyboardButton("✅ تحقق", callback_data="verify_sub")]]
        await message.reply_text(
            f"⚠️ <b>الاشتراك الإجباري</b>\n\nعليك الاشتراك في:\n@{ch}",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode=ParseMode.HTML
        )
        return
    
    if not is_admin(user.id, data):
        await message.reply_text("🚫 <b>هذا البوت للأدمن فقط.</b>", parse_mode=ParseMode.HTML)
        return
    
    await show_main_menu(update, context, edit=False)

async def show_main_menu(update: Update, context, edit=True):
    data = load_data()
    user = update.effective_user
    if user is None:
        return
    
    storage_status = "☁️ Gist" if (GIST_ID and GITHUB_TOKEN) else "💾 محلي"
    
    text = (
        f"👋 أهلاً <b>{user.first_name}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🤖 <b>بوت النشر الاحترافي v6.0</b>\n\n"
        f"📌 القناة الأساسية: @{MY_CHANNEL}\n"
        f"👤 الأدمن: <code>{ADMIN_ID}</code>\n"
        f"📢 القنوات: <b>{len(data['channels'])}</b>\n"
        f"🔒 اشتراك إجباري: <b>{len(data['forced_channels'])}</b>\n"
        f"✏️ العلامة: <code>{data['watermark']}</code>\n"
        f"📊 المنشورات: <b>{format_number(data['stats']['total_posts'])}</b>\n"
        f"💾 التخزين: <b>{storage_status}</b>\n"
        f"━━━━━━━━━━━━━━━━━━"
    )
    
    kb = [
        [InlineKeyboardButton("📢 القنوات", callback_data="menu_channels"),
         InlineKeyboardButton("🔒 الاشتراك الإجباري", callback_data="menu_forced")],
        [InlineKeyboardButton("✏️ العلامة المائية", callback_data="menu_watermark"),
         InlineKeyboardButton("⚙️ الإعدادات", callback_data="menu_settings")],
        [InlineKeyboardButton("📨 نشر رسالة محفوظة", callback_data="broadcast"),
         InlineKeyboardButton("📊 الإحصائيات", callback_data="stats")],
        [InlineKeyboardButton("🔍 فحص القنوات", callback_data="check_channels"),
         InlineKeyboardButton("👥 إدارة الأدمن", callback_data="menu_admins")],
        [InlineKeyboardButton("📝 الكلمات الممنوعة", callback_data="menu_blacklist"),
         InlineKeyboardButton("📋 قناة اللوج", callback_data="menu_log")],
        [InlineKeyboardButton("🔄 تحديث", callback_data="home")],
    ]
    
    markup = InlineKeyboardMarkup(kb)
    if edit and update.callback_query:
        try:
            await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)
        except:
            pass
    else:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)

# ============================================================
# ============ معالج الأزرار ============
# ============================================================
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if q is None or q.from_user is None:
        return
    
    await q.answer()
    data = load_data()
    uid = q.from_user.id
    
    if not is_admin(uid, data):
        return await q.answer("🚫 للأدمن فقط", show_alert=True)
    
    action = q.data
    
    try:
        if action == "home":
            return await show_main_menu(update, context)
        
        if action == "verify_sub":
            ok, ch = await check_subscription(uid, context)
            if ok:
                return await show_main_menu(update, context)
            return await q.answer(f"❌ لم تشترك في @{ch}", show_alert=True)
        
        if action == "check_channels":
            await q.edit_message_text("🔍 جاري الفحص...")
            results = await check_all_channels(context, data)
            txt = "🔍 <b>نتائج الفحص</b>\n\n" + "\n".join(results) if results else "⚠️ لا توجد قنوات"
            kb = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_channels")]]
            return await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "menu_channels":
            return await show_channels_menu(update, context)
        
        if action == "add_channel":
            context.user_data["state"] = "wait_channel"
            return await q.edit_message_text(
                "📢 <b>أرسل يوزر القناة</b>\nمثال: <code>@mychannel</code>",
                parse_mode=ParseMode.HTML
            )
        
        if action == "del_channel_menu":
            if not data["channels"]:
                return await q.answer("لا توجد قنوات", show_alert=True)
            kb = []
            for c in data["channels"]:
                if c.lower() == MY_CHANNEL.lower():
                    kb.append([InlineKeyboardButton(f"🔒 @{c} (أساسية)", callback_data="noop")])
                else:
                    kb.append([InlineKeyboardButton(f"❌ @{c}", callback_data=f"del_ch_{c}")])
            kb.append([InlineKeyboardButton("🔙 رجوع", callback_data="menu_channels")])
            return await q.edit_message_text("اختر للحذف:", reply_markup=InlineKeyboardMarkup(kb))
        
        if action == "noop":
            return await q.answer("🔒 لا يمكن حذف القناة الأساسية", show_alert=True)
        
        if action.startswith("del_ch_"):
            ch = action[7:]
            if ch.lower() == MY_CHANNEL.lower():
                return await q.answer("⛔ لا يمكن حذف القناة الأساسية!", show_alert=True)
            if ch in data["channels"]:
                data["channels"].remove(ch)
                save_data(data, sync_gist=True)
            await q.answer(f"✅ حُذفت @{ch}", show_alert=True)
            return await show_channels_menu(update, context)
        
        if action == "menu_forced":
            return await show_forced_menu(update, context)
        
        if action == "add_forced":
            context.user_data["state"] = "wait_forced"
            return await q.edit_message_text("🔒 <b>أرسل يوزر قناة الاشتراك الإجباري</b>", parse_mode=ParseMode.HTML)
        
        if action == "del_forced_menu":
            if not data["forced_channels"]:
                return await q.answer("لا توجد قنوات", show_alert=True)
            kb = [[InlineKeyboardButton(f"❌ @{c}", callback_data=f"del_fc_{c}")] for c in data["forced_channels"]]
            kb.append([InlineKeyboardButton("🔙 رجوع", callback_data="menu_forced")])
            return await q.edit_message_text("اختر للحذف:", reply_markup=InlineKeyboardMarkup(kb))
        
        if action.startswith("del_fc_"):
            ch = action[7:]
            if ch in data["forced_channels"]:
                data["forced_channels"].remove(ch)
                save_data(data, sync_gist=True)
            await q.answer(f"✅ حُذفت @{ch}", show_alert=True)
            return await show_forced_menu(update, context)
        
        if action == "menu_watermark":
            text = (
                f"✏️ <b>العلامة المائية</b>\n\n"
                f"الحالية: <code>{data['watermark']}</code>\n"
                f"التوقيع: <code>{data.get('signature', '')}</code>"
            )
            kb = [
                [InlineKeyboardButton("✏️ تغيير العلامة", callback_data="set_watermark")],
                [InlineKeyboardButton("📝 تغيير التوقيع", callback_data="set_signature")],
                [InlineKeyboardButton(f"{'✅' if data.get('auto_replace_links') else '❌'} استبدال الروابط", callback_data="toggle_links")],
                [InlineKeyboardButton(f"{'✅' if data.get('auto_replace_usernames') else '❌'} استبدال اليوزرات", callback_data="toggle_users")],
                [InlineKeyboardButton(f"{'✅' if data.get('append_watermark') else '❌'} إضافة التوقيع", callback_data="toggle_signature")],
                [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
            ]
            return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "set_watermark":
            context.user_data["state"] = "wait_watermark"
            return await q.edit_message_text("✏️ أرسل العلامة الجديدة:")
        
        if action == "set_signature":
            context.user_data["state"] = "wait_signature"
            return await q.edit_message_text("📝 أرسل التوقيع الجديد:")
        
        if action == "toggle_links":
            data["auto_replace_links"] = not data.get("auto_replace_links", True)
            save_data(data, sync_gist=True)
            return await q.answer(f"{'✅' if data['auto_replace_links'] else '❌'}", show_alert=True)
        
        if action == "toggle_users":
            data["auto_replace_usernames"] = not data.get("auto_replace_usernames", True)
            save_data(data, sync_gist=True)
            return await q.answer(f"{'✅' if data['auto_replace_usernames'] else '❌'}", show_alert=True)
        
        if action == "toggle_signature":
            data["append_watermark"] = not data.get("append_watermark", True)
            save_data(data, sync_gist=True)
            return await q.answer(f"{'✅' if data['append_watermark'] else '❌'}", show_alert=True)
        
        if action == "menu_settings":
            text = (
                f"⚙️ <b>الإعدادات</b>\n\n"
                f"⏱️ التأخير: <b>{data.get('delay_between_channels', 0.5)}s</b>\n"
                f"🗑️ حذف تلقائي: <b>{data.get('auto_delete_after', 0)}s</b>\n"
                f"🟢 الحالة: <b>{'مفعّل' if data['enabled'] else 'متوقف'}</b>\n"
                f"💾 Gist: <b>{'مفعّل ✅' if (GIST_ID and GITHUB_TOKEN) else 'معطّل ❌'}</b>"
            )
            kb = [
                [InlineKeyboardButton("⏱️ تغيير التأخير", callback_data="set_delay")],
                [InlineKeyboardButton("🗑️ الحذف التلقائي", callback_data="set_autodelete")],
                [InlineKeyboardButton(f"{'⏸️ إيقاف' if data['enabled'] else '▶️ تشغيل'}", callback_data="toggle_enabled")],
                [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
            ]
            return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "set_delay":
            context.user_data["state"] = "wait_delay"
            return await q.edit_message_text("⏱️ أرسل التأخير بالثواني:")
        
        if action == "set_autodelete":
            context.user_data["state"] = "wait_autodelete"
            return await q.edit_message_text("🗑️ أرسل مدة الحذف التلقائي (0 = معطل):")
        
        if action == "toggle_enabled":
            data["enabled"] = not data["enabled"]
            save_data(data, sync_gist=True)
            return await q.edit_message_text(f"{'✅ مفعّل' if data['enabled'] else '⏸️ متوقف'}")
        
        if action == "stats":
            s = data["stats"]
            total = s["success"] + s["failed"]
            rate = (s["success"] / total * 100) if total > 0 else 0
            text = (
                f"📊 <b>الإحصائيات</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📨 المنشورات: <b>{format_number(s['total_posts'])}</b>\n"
                f"✅ نجح: <b>{format_number(s['success'])}</b>\n"
                f"❌ فشل: <b>{format_number(s['failed'])}</b>\n"
                f"📈 النجاح: <b>{rate:.1f}%</b>\n"
                f"🕐 بدأ: <b>{time_ago(s['started_at'])}</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"📢 القنوات: <b>{len(data['channels'])}</b>\n"
                f"🔒 اشتراك: <b>{len(data['forced_channels'])}</b>"
            )
            kb = [[InlineKeyboardButton("🔄 تحديث", callback_data="stats")],
                  [InlineKeyboardButton("🔙 رجوع", callback_data="home")]]
            return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "broadcast":
            if not data.get("last_message"):
                return await q.answer("❌ لا توجد رسالة محفوظة", show_alert=True)
            if not data["channels"]:
                return await q.answer("❌ لا توجد قنوات", show_alert=True)
            await q.edit_message_text("⏳ جاري النشر...")
            ok, fail, errs = await publish_to_all(context, data["last_message"], data)
            txt = f"✅ <b>تم النشر</b>\n\n✔️ نجح: <b>{ok}</b>\n❌ فشل: <b>{fail}</b>"
            if errs:
                txt += "\n\n<b>أخطاء:</b>\n" + "\n".join(errs[:10])
            kb = [[InlineKeyboardButton("🔙 رجوع", callback_data="home")]]
            return await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "menu_admins":
            admins_txt = "\n".join([f"👤 <code>{a}</code>" for a in data["admins"]])
            text = f"👥 <b>الأدمن</b>\n\n{admins_txt}"
            kb = [
                [InlineKeyboardButton("➕ إضافة أدمن", callback_data="add_admin")],
                [InlineKeyboardButton("➖ حذف أدمن", callback_data="del_admin_menu")],
                [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
            ]
            return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "add_admin":
            context.user_data["state"] = "wait_admin"
            return await q.edit_message_text("👤 أرسل ID الأدمن:")
        
        if action == "del_admin_menu":
            if len(data["admins"]) <= 1:
                return await q.answer("لا يمكن حذف الأدمن الوحيد!", show_alert=True)
            kb = [[InlineKeyboardButton(f"❌ {a}", callback_data=f"del_adm_{a}")] for a in data["admins"] if a != ADMIN_ID]
            kb.append([InlineKeyboardButton("🔙 رجوع", callback_data="menu_admins")])
            return await q.edit_message_text("اختر للحذف:", reply_markup=InlineKeyboardMarkup(kb))
        
        if action.startswith("del_adm_"):
            aid = int(action[8:])
            if aid in data["admins"] and aid != ADMIN_ID:
                data["admins"].remove(aid)
                save_data(data, sync_gist=True)
            await q.answer("✅ تم", show_alert=True)
            return await q.edit_message_text("✅ تم الحذف")
        
        if action == "menu_blacklist":
            words = data.get("blacklist_words", [])
            txt = "📝 <b>الكلمات الممنوعة</b>\n\n"
            txt += "\n".join([f"• <code>{w}</code>" for w in words]) if words else "لا توجد"
            kb = [
                [InlineKeyboardButton("➕ إضافة", callback_data="add_word")],
                [InlineKeyboardButton("🗑️ مسح الكل", callback_data="clear_words")],
                [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
            ]
            return await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "add_word":
            context.user_data["state"] = "wait_word"
            return await q.edit_message_text("📝 أرسل الكلمة:")
        
        if action == "clear_words":
            data["blacklist_words"] = []
            save_data(data, sync_gist=True)
            return await q.answer("✅ تم المسح", show_alert=True)
        
        if action == "menu_log":
            log_ch = data.get("log_channel")
            text = f"📋 <b>قناة اللوج</b>\n\n{log_ch or 'غير مفعّلة'}"
            kb = [
                [InlineKeyboardButton("✏️ تعيين", callback_data="set_log")],
                [InlineKeyboardButton("🗑️ إزالة", callback_data="clear_log")],
                [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
            ]
            return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
        
        if action == "set_log":
            context.user_data["state"] = "wait_log"
            return await q.edit_message_text("📋 أرسل يوزر قناة اللوج:")
        
        if action == "clear_log":
            data["log_channel"] = None
            save_data(data, sync_gist=True)
            return await q.answer("✅ تم", show_alert=True)
    
    except Exception as e:
        logger.error(f"خطأ في button_handler: {e}")
        try:
            await q.answer("⚠️ حدث خطأ", show_alert=True)
        except:
            pass

async def show_channels_menu(update, context):
    q = update.callback_query
    if q is None:
        return
    data = load_data()
    chs = data["channels"]
    txt = f"📢 <b>قنوات النشر</b> ({len(chs)})\n\n"
    for c in chs:
        if c.lower() == MY_CHANNEL.lower():
            txt += f"• 🔒 @{c} <i>(أساسية - لا تُحذف)</i>\n"
        else:
            txt += f"• @{c}\n"
    if not chs:
        txt += "لا توجد قنوات"
    kb = [
        [InlineKeyboardButton("➕ إضافة قناة", callback_data="add_channel")],
        [InlineKeyboardButton("🗑️ حذف قناة", callback_data="del_channel_menu")],
        [InlineKeyboardButton("🔍 فحص القنوات", callback_data="check_channels")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
    ]
    try:
        await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    except:
        pass

async def show_forced_menu(update, context):
    q = update.callback_query
    if q is None:
        return
    data = load_data()
    chs = data["forced_channels"]
    txt = f"🔒 <b>الاشتراك الإجباري</b> ({len(chs)})\n\n"
    txt += "\n".join([f"• @{c}" for c in chs]) if chs else "لا توجد"
    kb = [
        [InlineKeyboardButton("➕ إضافة", callback_data="add_forced")],
        [InlineKeyboardButton("🗑️ حذف", callback_data="del_forced_menu")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
    ]
    try:
        await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    except:
        pass

# ============================================================
# ============ معالج الرسائل (محصّن) ============
# ============================================================
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # ✅ حماية من None
    user = update.effective_user
    if user is None:
        return
    
    message = update.effective_message
    if message is None:
        return
    
    data = load_data()
    
    if not is_admin(user.id, data):
        return
    
    if rate_limited(user.id):
        return await message.reply_text("⏳ انتظر قليلاً...")
    
    state = context.user_data.get("state")
    text = message.text or ""
    
    if state == "wait_channel":
        ch = clean_username(text)
        if not ch:
            return await message.reply_text("❌ يوزر غير صالح")
        if ch in data["channels"]:
            return await message.reply_text(f"⚠️ @{ch} موجودة")
        data["channels"].append(ch)
        save_data(data, sync_gist=True)
        context.user_data["state"] = None
        return await message.reply_text(f"✅ أُضيفت @{ch}")
    
    if state == "wait_forced":
        ch = clean_username(text)
        if ch and ch not in data["forced_channels"]:
            data["forced_channels"].append(ch)
            save_data(data, sync_gist=True)
        context.user_data["state"] = None
        return await message.reply_text(f"✅ أُضيفت @{ch}")
    
    if state == "wait_watermark":
        data["watermark"] = text.strip()
        save_data(data, sync_gist=True)
        context.user_data["state"] = None
        return await message.reply_text(f"✅ العلامة: {text}")
    
    if state == "wait_signature":
        data["signature"] = text.strip()
        save_data(data, sync_gist=True)
        context.user_data["state"] = None
        return await message.reply_text(f"✅ التوقيع: {text}")
    
    if state == "wait_admin":
        try:
            aid = int(text.strip())
            if aid not in data["admins"]:
                data["admins"].append(aid)
                save_data(data, sync_gist=True)
            context.user_data["state"] = None
            return await message.reply_text(f"✅ أُضيف الأدمن {aid}")
        except:
            return await message.reply_text("❌ ID غير صالح")
    
    if state == "wait_word":
        w = text.strip().lower()
        if w and w not in data["blacklist_words"]:
            data["blacklist_words"].append(w)
            save_data(data, sync_gist=True)
        context.user_data["state"] = None
        return await message.reply_text(f"✅ الكلمة: {w}")
    
    if state == "wait_delay":
        try:
            data["delay_between_channels"] = float(text.strip())
            save_data(data, sync_gist=True)
            context.user_data["state"] = None
            return await message.reply_text(f"✅ التأخير: {data['delay_between_channels']}s")
        except:
            return await message.reply_text("❌ رقم غير صالح")
    
    if state == "wait_autodelete":
        try:
            data["auto_delete_after"] = int(text.strip())
            save_data(data, sync_gist=True)
            context.user_data["state"] = None
            return await message.reply_text(f"✅ الحذف: {data['auto_delete_after']}s")
        except:
            return await message.reply_text("❌ رقم غير صالح")
    
    if state == "wait_log":
        ch = clean_username(text)
        data["log_channel"] = ch
        save_data(data, sync_gist=True)
        context.user_data["state"] = None
        return await message.reply_text(f"✅ اللوج: @{ch}")
    
    for word in data.get("blacklist_words", []):
        if word in text.lower():
            return await message.reply_text(f"⛔ كلمة ممنوعة: {word}")
    
    msg_data = {
        "text": add_signature(replace_links(text, data), data) if text else None,
        "caption": None, "photo": None, "video": None, "document": None, "audio": None,
    }
    
    if message.photo:
        msg_data["photo"] = message.photo[-1].file_id
        msg_data["caption"] = add_signature(replace_links(message.caption or "", data), data)
    elif message.video:
        msg_data["video"] = message.video.file_id
        msg_data["caption"] = add_signature(replace_links(message.caption or "", data), data)
    elif message.document:
        msg_data["document"] = message.document.file_id
        msg_data["caption"] = add_signature(replace_links(message.caption or "", data), data)
    elif message.audio:
        msg_data["audio"] = message.audio.file_id
        msg_data["caption"] = add_signature(replace_links(message.caption or "", data), data)
    
    data["last_message"] = msg_data
    data["stats"]["total_posts"] += 1
    save_data(data, sync_gist=True)
    
    if not data["channels"]:
        return await message.reply_text("⚠️ لا توجد قنوات.")
    
    status_msg = await message.reply_text("⏳ جاري النشر...")
    ok, fail, errs = await publish_to_all(context, msg_data, data)
    
    if fail == 0 and ok > 0:
        txt = f"✅ <b>تم النشر بنجاح</b>\n\n✔️ نجح في: <b>{ok}</b> قناة"
    elif ok == 0:
        txt = f"❌ <b>فشل النشر</b>\n\n❌ فشل: <b>{fail}</b>\n\n<b>الأسباب:</b>\n" + "\n".join(errs[:10])
    else:
        txt = f"⚠️ <b>نشر جزئي</b>\n\n✔️ نجح: <b>{ok}</b>\n❌ فشل: <b>{fail}</b>\n\n<b>أخطاء:</b>\n" + "\n".join(errs[:10])
    
    await status_msg.edit_text(txt, parse_mode=ParseMode.HTML)
    
    if data.get("log_channel"):
        try:
            await context.bot.send_message(
                f"@{data['log_channel']}",
                f"📝 <b>تقرير النشر</b>\n✅ نجح: {ok} | ❌ فشل: {fail}\n🕐 {datetime.now().strftime('%Y-%m-%d %H:%M')}"
                + ("\n\n" + "\n".join(errs[:5]) if errs else ""),
                parse_mode=ParseMode.HTML
            )
        except:
            pass

# ============================================================
# ============ أوامر ============
# ============================================================
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user is None:
        return
    context.user_data["state"] = None
    if update.effective_message:
        await update.effective_message.reply_text("✅ تم الإلغاء")

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user is None or update.effective_message is None:
        return
    txt = (
        "📖 <b>الأوامر</b>\n\n"
        "/start - لوحة التحكم\n"
        "/help - المساعدة\n"
        "/cancel - إلغاء\n"
        "/ping - فحص السرعة\n"
        "/backup - نسخة احتياطية\n"
    )
    await update.effective_message.reply_text(txt, parse_mode=ParseMode.HTML)

async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user is None or update.effective_message is None:
        return
    t = time.time()
    m = await update.effective_message.reply_text("🏓...")
    delta = (time.time() - t) * 1000
    await m.edit_text(f"🏓 <b>Pong!</b>\n⚡ {delta:.2f}ms", parse_mode=ParseMode.HTML)

async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user is None or update.effective_message is None:
        return
    if not is_admin(update.effective_user.id, load_data()):
        return
    if DATA_FILE.exists():
        await update.effective_message.reply_document(
            document=DATA_FILE.open("rb"),
            filename=f"backup_{datetime.now().strftime('%Y%m%d_%H%M')}.json",
            caption="📦 نسخة احتياطية"
        )

# ============================================================
# ============ Error Handler ============
# ============================================================
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"⚠️ خطأ: {context.error}", exc_info=context.error)

# ============================================================
# ============ خادم Ping ============
# ============================================================
def _run_ping_server(port):
    class PingHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Bot is alive!")
        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()
        def log_message(self, *args): pass
    
    try:
        server = HTTPServer(("0.0.0.0", port), PingHandler)
        server.serve_forever()
    except:
        pass

def keep_alive():
    port = int(os.getenv("PORT", 10000))
    p = Process(target=_run_ping_server, args=(port,), daemon=True)
    p.start()
    logger.info(f"✅ Ping server on :{port}")
    time.sleep(1)

# ============================================================
# ============ التشغيل ============
# ============================================================
async def post_init(app: Application):
    if GIST_ID and GITHUB_TOKEN:
        remote = await load_data_from_gist()
        if remote:
            for k, v in remote.items():
                if k == "channels":
                    if MY_CHANNEL not in v:
                        v.insert(0, MY_CHANNEL)
                DEFAULT_DATA[k] = v
            save_data(DEFAULT_DATA)
            logger.info("✅ تم تحميل البيانات من Gist")
    
    try:
        await app.bot.set_my_commands([
            BotCommand("start", "لوحة التحكم"),
            BotCommand("help", "المساعدة"),
            BotCommand("cancel", "إلغاء"),
            BotCommand("ping", "فحص السرعة"),
            BotCommand("backup", "نسخة احتياطية"),
        ])
    except Exception as e:
        logger.warning(f"set_my_commands: {e}")
    
    logger.info("✅ البوت جاهز!")

def main():
    if not BOT_TOKEN:
        logger.error("❌ BOT_TOKEN غير موجود!")
        return
    
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    
    keep_alive()
    
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_message))
    app.add_error_handler(error_handler)
    
    logger.info("🚀 تشغيل البوت (polling)...")
    
    # ✅ استقبال الرسائل والأزرار فقط — لا قنوات ولا خدمات
    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=[
            "message",
            "callback_query",
            "edited_message",
        ]
    )

if __name__ == "__main__":
    main()
