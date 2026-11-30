# -*- coding: utf-8 -*-
"""
بوت تلجرام احترافي لنشر الرسائل في قنوات متعددة
الإصدار: 2.0
المطور: مخصص لـ @Journalist_Gazan
"""

import os
import re
import json
import time
import asyncio
import logging
import random
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand, BotCommandScopeChat
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ContextTypes, filters
)
from telegram.constants import ParseMode

# ============================================================
# ============ الإعدادات الأساسية ============
# ============================================================
BOT_TOKEN   = os.getenv("BOT_TOKEN", "ضع_التوكن_هنا")
ADMIN_ID    = int(os.getenv("ADMIN_ID", "5152475824"))
MY_CHANNEL  = os.getenv("MY_CHANNEL", "Journalist_Gazan")
DATA_FILE   = Path("data.json")
LOG_FILE    = Path("bot.log")
MAX_RETRIES = 3
DELAY_BETWEEN = 0.4
RATE_LIMIT_SECONDS = 2

# ============================================================
# ============ نظام السجلات ============
# ============================================================
logging.basicConfig(
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    level=logging.INFO,
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("ForwardBot")

# ============================================================
# ============ إدارة البيانات ============
# ============================================================
DEFAULT_DATA = {
    "channels": [],              # قنوات النشر
    "forced_channels": [],       # الاشتراك الإجباري
    "admins": [ADMIN_ID],        # قائمة الأدمن
    "last_message": None,        # آخر رسالة
    "watermark": f"@{MY_CHANNEL}",
    "enabled": True,
    "auto_replace_links": True,  # تبديل الروابط تلقائياً
    "auto_replace_usernames": True,
    "append_watermark": True,    # إضافة العلامة في نهاية الرسالة
    "signature": f"\n\n📌 @{MY_CHANNEL}",  # توقيع يُضاف
    "delay_between_channels": 0.5,
    "stats": {
        "total_posts": 0,
        "success": 0,
        "failed": 0,
        "started_at": datetime.now().isoformat()
    },
    "scheduled_posts": [],       # منشورات مجدولة
    "blacklist_words": [],       # كلمات ممنوعة
    "auto_delete_after": 0,      # حذف تلقائي بعد X ثانية (0 = معطل)
    "anti_spam_users": [],       # المستخدمين المحظورين
    "log_channel": None,         # قناة لوج
    "daily_report": True,        # تقرير يومي
}

def load_data() -> dict:
    if DATA_FILE.exists():
        try:
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                # دمج المفاتيح الناقصة
                for k, v in DEFAULT_DATA.items():
                    data.setdefault(k, v)
                return data
        except Exception as e:
            logger.error(f"خطأ في قراءة البيانات: {e}")
    return DEFAULT_DATA.copy()

def save_data(data: dict):
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"خطأ في حفظ البيانات: {e}")

# ============================================================
# ============ أدوات مساعدة ============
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
    """استبدال الروابط واليوزرات"""
    if not text:
        return text
    wm = data.get("watermark", f"@{MY_CHANNEL}")
    wm_user = wm if wm.startswith("@") else f"@{wm}"
    
    if data.get("auto_replace_links", True):
        text = re.sub(
            r"https?://t\.me/[^\s]+",
            f"https://t.me/{MY_CHANNEL}",
            text
        )
    
    if data.get("auto_replace_usernames", True):
        # استبدال @username (عدا يوزر قناتك نفسه)
        def repl(m):
            uname = m.group(0)
            if MY_CHANNEL.lower() in uname.lower():
                return uname
            return wm_user
        text = re.sub(r"@[A-Za-z0-9_]{4,32}", repl, text)
    
    return text

def add_signature(text: str, data: dict) -> str:
    """إضافة التوقيع في نهاية الرسالة"""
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

# ============================================================
# ============ منع التكرار (Anti-Flood) ============
# ============================================================
user_last_action = defaultdict(float)

def rate_limited(user_id: int) -> bool:
    now = time.time()
    if now - user_last_action[user_id] < RATE_LIMIT_SECONDS:
        return True
    user_last_action[user_id] = now
    return False

# ============================================================
# ============ التحقق من الاشتراك الإجباري ============
# ============================================================
async def check_subscription(user_id: int, context: ContextTypes.DEFAULT_TYPE):
    data = load_data()
    for ch in data.get("forced_channels", []):
        try:
            member = await context.bot.get_chat_member(f"@{ch}", user_id)
            if member.status in ("left", "kicked"):
                return False, ch
        except Exception as e:
            logger.warning(f"فشل فحص الاشتراك @{ch}: {e}")
            continue
    return True, None

# ============================================================
# ============ النشر في القنوات ============
# ============================================================
async def publish_to_all(context, msg: dict, data: dict, exclude=None):
    """نشر رسالة في جميع القنوات مع إعادة المحاولة"""
    ok, fail = 0, 0
    errors = []
    exclude = exclude or []
    delay = data.get("delay_between_channels", DELAY_BETWEEN)
    
    for ch in data.get("channels", []):
        if ch in exclude:
            continue
        target = f"@{ch}"
        attempt = 0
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
                
                # حذف تلقائي
                if data.get("auto_delete_after", 0) > 0:
                    asyncio.create_task(auto_delete(context, target, sent.message_id, data["auto_delete_after"]))
                
                break
            except Exception as e:
                attempt += 1
                logger.error(f"[{attempt}/{MAX_RETRIES}] فشل @{ch}: {e}")
                if attempt >= MAX_RETRIES:
                    fail += 1
                    errors.append(f"@{ch}: {str(e)[:50]}")
                else:
                    await asyncio.sleep(1.5)
        await asyncio.sleep(delay)
    
    data["stats"]["success"] += ok
    data["stats"]["failed"] += fail
    save_data(data)
    return ok, fail, errors

async def auto_delete(context, chat, message_id, seconds):
    await asyncio.sleep(seconds)
    try:
        await context.bot.delete_message(chat, message_id)
    except:
        pass

# ============================================================
# ============ لوحة التحكم الرئيسية ============
# ============================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    data = load_data()
    
    # فحص الاشتراك
    ok, ch = await check_subscription(user.id, context)
    if not ok:
        kb = [[InlineKeyboardButton("📢 اشترك بالقناة", url=f"https://t.me/{ch}")],
              [InlineKeyboardButton("✅ تحقق من الاشتراك", callback_data="verify_sub")]]
        await update.message.reply_text(
            f"⚠️ <b>الاشتراك الإجباري</b>\n\n"
            f"عليك الاشتراك في القناة أولاً:\n@{ch}",
            reply_markup=InlineKeyboardMarkup(kb),
            parse_mode=ParseMode.HTML
        )
        return
    
    if not is_admin(user.id, data):
        await update.message.reply_text(
            "🚫 <b>هذا البوت للأدمن فقط.</b>",
            parse_mode=ParseMode.HTML
        )
        return
    
    await show_main_menu(update, context, edit=False)

async def show_main_menu(update, context, edit=True):
    data = load_data()
    user = update.effective_user
    
    text = (
        f"👋 أهلاً <b>{user.first_name}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🤖 <b>بوت النشر الاحترافي</b>\n\n"
        f"📌 القناة الأساسية: @{MY_CHANNEL}\n"
        f"👤 الأدمن: <code>{ADMIN_ID}</code>\n"
        f"📢 قنوات النشر: <b>{len(data['channels'])}</b>\n"
        f"🔒 اشتراك إجباري: <b>{len(data['forced_channels'])}</b>\n"
        f"✏️ العلامة: <code>{data['watermark']}</code>\n"
        f"📊 إجمالي المنشورات: <b>{format_number(data['stats']['total_posts'])}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"⬇️ اختر من القائمة:"
    )
    
    kb = [
        [InlineKeyboardButton("📢 القنوات", callback_data="menu_channels"),
         InlineKeyboardButton("🔒 الاشتراك الإجباري", callback_data="menu_forced")],
        [InlineKeyboardButton("✏️ العلامة المائية", callback_data="menu_watermark"),
         InlineKeyboardButton("⚙️ الإعدادات", callback_data="menu_settings")],
        [InlineKeyboardButton("📨 نشر رسالة محفوظة", callback_data="broadcast"),
         InlineKeyboardButton("📊 الإحصائيات", callback_data="stats")],
        [InlineKeyboardButton("👥 إدارة الأدمن", callback_data="menu_admins"),
         InlineKeyboardButton("📝 الكلمات الممنوعة", callback_data="menu_blacklist")],
        [InlineKeyboardButton("📅 المنشورات المجدولة", callback_data="menu_scheduled"),
         InlineKeyboardButton("📋 قناة اللوج", callback_data="menu_log")],
        [InlineKeyboardButton("🧹 مسح جميع القنوات", callback_data="clear_channels"),
         InlineKeyboardButton("🔄 تحديث", callback_data="home")],
    ]
    
    markup = InlineKeyboardMarkup(kb)
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)
    else:
        await update.message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)

# ============================================================
# ============ معالج الأزرار ============
# ============================================================
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = load_data()
    uid = q.from_user.id
    
    if not is_admin(uid, data):
        return await q.answer("🚫 للأدمن فقط", show_alert=True)
    
    action = q.data
    
    # ===== القوائم =====
    if action == "home":
        return await show_main_menu(update, context)
    
    if action == "verify_sub":
        ok, ch = await check_subscription(uid, context)
        if ok:
            return await show_main_menu(update, context)
        return await q.answer(f"❌ لم تشترك في @{ch}", show_alert=True)
    
    # ===== القنوات =====
    if action == "menu_channels":
        return await show_channels_menu(update, context)
    
    if action == "add_channel":
        context.user_data["state"] = "wait_channel"
        return await q.edit_message_text(
            "📢 <b>أرسل يوزر القناة</b>\n"
            "مثال: <code>@mychannel</code>\n\n"
            "❌ للإلغاء: /cancel",
            parse_mode=ParseMode.HTML
        )
    
    if action == "del_channel_menu":
        if not data["channels"]:
            return await q.answer("لا توجد قنوات", show_alert=True)
        kb = [[InlineKeyboardButton(f"❌ @{c}", callback_data=f"del_ch_{c}")] for c in data["channels"]]
        kb.append([InlineKeyboardButton("🔙 رجوع", callback_data="menu_channels")])
        return await q.edit_message_text("اختر القناة للحذف:", reply_markup=InlineKeyboardMarkup(kb))
    
    if action.startswith("del_ch_"):
        ch = action[7:]
        if ch in data["channels"]:
            data["channels"].remove(ch)
            save_data(data)
        await q.answer(f"✅ تم حذف @{ch}", show_alert=True)
        return await show_channels_menu(update, context)
    
    # ===== الاشتراك الإجباري =====
    if action == "menu_forced":
        return await show_forced_menu(update, context)
    
    if action == "add_forced":
        context.user_data["state"] = "wait_forced"
        return await q.edit_message_text(
            "🔒 <b>أرسل يوزر قناة الاشتراك الإجباري</b>\n"
            "مثال: <code>@mychannel</code>",
            parse_mode=ParseMode.HTML
        )
    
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
            save_data(data)
        await q.answer(f"✅ تم حذف @{ch}", show_alert=True)
        return await show_forced_menu(update, context)
    
    # ===== العلامة المائية =====
    if action == "menu_watermark":
        text = (
            f"✏️ <b>إعدادات العلامة المائية</b>\n\n"
            f"الحالية: <code>{data['watermark']}</code>\n"
            f"التوقيع: <code>{data.get('signature', 'لا يوجد')}</code>\n\n"
            f"🔹 استبدال الروابط: {'✅' if data.get('auto_replace_links') else '❌'}\n"
            f"🔹 استبدال اليوزرات: {'✅' if data.get('auto_replace_usernames') else '❌'}\n"
            f"🔹 إضافة التوقيع: {'✅' if data.get('append_watermark') else '❌'}"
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
        return await q.edit_message_text("✏️ أرسل العلامة المائية الجديدة (مثال: <code>@Journalist_Gazan</code>):", parse_mode=ParseMode.HTML)
    
    if action == "set_signature":
        context.user_data["state"] = "wait_signature"
        return await q.edit_message_text("📝 أرسل التوقيع الجديد (يُضاف تلقائياً لكل رسالة):", parse_mode=ParseMode.HTML)
    
    if action == "toggle_links":
        data["auto_replace_links"] = not data.get("auto_replace_links", True)
        save_data(data)
        return await button_handler(update, context) if q.data != "toggle_links" else await q.edit_message_text(
            f"✅ تم {'تفعيل' if data['auto_replace_links'] else 'تعطيل'} استبدال الروابط"
        )
    
    if action == "toggle_users":
        data["auto_replace_usernames"] = not data.get("auto_replace_usernames", True)
        save_data(data)
        return await q.edit_message_text(f"✅ تم {'تفعيل' if data['auto_replace_usernames'] else 'تعطيل'} استبدال اليوزرات")
    
    if action == "toggle_signature":
        data["append_watermark"] = not data.get("append_watermark", True)
        save_data(data)
        return await q.edit_message_text(f"✅ تم {'تفعيل' if data['append_watermark'] else 'تعطيل'} إضافة التوقيع")
    
    # ===== الإعدادات =====
    if action == "menu_settings":
        text = (
            f"⚙️ <b>الإعدادات المتقدمة</b>\n\n"
            f"⏱️ تأخير بين القنوات: <b>{data.get('delay_between_channels', 0.5)}s</b>\n"
            f"🗑️ حذف تلقائي بعد: <b>{data.get('auto_delete_after', 0)}s</b> (0 = معطل)\n"
            f"🟢 الحالة: <b>{'مفعّل' if data['enabled'] else 'متوقف'}</b>\n"
        )
        kb = [
            [InlineKeyboardButton("⏱️ تغيير التأخير", callback_data="set_delay")],
            [InlineKeyboardButton("🗑️ الحذف التلقائي", callback_data="set_autodelete")],
            [InlineKeyboardButton(f"{'⏸️ إيقاف' if data['enabled'] else '▶️ تشغيل'} البوت", callback_data="toggle_enabled")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
        ]
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    
    if action == "set_delay":
        context.user_data["state"] = "wait_delay"
        return await q.edit_message_text("⏱️ أرسل التأخير بالثواني (مثال: <code>0.5</code>):", parse_mode=ParseMode.HTML)
    
    if action == "set_autodelete":
        context.user_data["state"] = "wait_autodelete"
        return await q.edit_message_text("🗑️ أرسل مدة الحذف التلقائي بالثواني (0 = معطل):", parse_mode=ParseMode.HTML)
    
    if action == "toggle_enabled":
        data["enabled"] = not data["enabled"]
        save_data(data)
        return await q.edit_message_text(f"{'✅ مفعّل' if data['enabled'] else '⏸️ متوقف'}")
    
    # ===== الإحصائيات =====
    if action == "stats":
        s = data["stats"]
        success_rate = (s["success"] / (s["success"] + s["failed"]) * 100) if (s["success"] + s["failed"]) > 0 else 0
        text = (
            f"📊 <b>الإحصائيات</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📨 إجمالي المنشورات: <b>{format_number(s['total_posts'])}</b>\n"
            f"✅ نجح: <b>{format_number(s['success'])}</b>\n"
            f"❌ فشل: <b>{format_number(s['failed'])}</b>\n"
            f"📈 معدل النجاح: <b>{success_rate:.1f}%</b>\n"
            f"🕐 بدأ منذ: <b>{time_ago(s['started_at'])}</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"📢 قنوات النشر: <b>{len(data['channels'])}</b>\n"
            f"🔒 اشتراك إجباري: <b>{len(data['forced_channels'])}</b>\n"
            f"👥 أدمن: <b>{len(data['admins'])}</b>\n"
        )
        kb = [[InlineKeyboardButton("🔄 تحديث", callback_data="stats")],
              [InlineKeyboardButton("🔙 رجوع", callback_data="home")]]
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    
    # ===== نشر الرسالة المحفوظة =====
    if action == "broadcast":
        if not data.get("last_message"):
            return await q.answer("❌ لا توجد رسالة محفوظة", show_alert=True)
        if not data["channels"]:
            return await q.answer("❌ لا توجد قنوات", show_alert=True)
        await q.edit_message_text("⏳ جاري النشر...")
        ok, fail, errs = await publish_to_all(context, data["last_message"], data)
        txt = f"✅ <b>تم النشر</b>\n\n✔️ نجح: <b>{ok}</b>\n❌ فشل: <b>{fail}</b>"
        if errs:
            txt += "\n\n<b>الأخطاء:</b>\n" + "\n".join(errs[:5])
        kb = [[InlineKeyboardButton("🔙 رجوع", callback_data="home")]]
        return await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    
    # ===== إدارة الأدمن =====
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
        return await q.edit_message_text("👤 أرسل ID الأدمن الجديد:")
    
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
            save_data(data)
        await q.answer("✅ تم الحذف", show_alert=True)
        return await button_handler(update, context) if q.data != "menu_admins" else None
    
    # ===== الكلمات الممنوعة =====
    if action == "menu_blacklist":
        words = data.get("blacklist_words", [])
        txt = "📝 <b>الكلمات الممنوعة</b>\n\n"
        txt += "\n".join([f"• <code>{w}</code>" for w in words]) if words else "لا توجد كلمات"
        kb = [
            [InlineKeyboardButton("➕ إضافة كلمة", callback_data="add_word")],
            [InlineKeyboardButton("🗑️ مسح الكل", callback_data="clear_words")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
        ]
        return await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    
    if action == "add_word":
        context.user_data["state"] = "wait_word"
        return await q.edit_message_text("📝 أرسل الكلمة الممنوعة:")
    
    if action == "clear_words":
        data["blacklist_words"] = []
        save_data(data)
        return await q.answer("✅ تم مسح الكلمات", show_alert=True)
    
    # ===== المنشورات المجدولة =====
    if action == "menu_scheduled":
        sched = data.get("scheduled_posts", [])
        txt = "📅 <b>المنشورات المجدولة</b>\n\n"
        if sched:
            for i, s in enumerate(sched, 1):
                txt += f"{i}. <code>{s.get('time', '?')}</code>\n"
        else:
            txt += "لا توجد منشورات مجدولة"
        kb = [[InlineKeyboardButton("🔙 رجوع", callback_data="home")]]
        return await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    
    # ===== قناة اللوج =====
    if action == "menu_log":
        log_ch = data.get("log_channel")
        text = f"📋 <b>قناة اللوج</b>\n\nالحالية: <code>{log_ch or 'غير مفعّلة'}</code>"
        kb = [
            [InlineKeyboardButton("✏️ تعيين قناة اللوج", callback_data="set_log")],
            [InlineKeyboardButton("🗑️ إزالة", callback_data="clear_log")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
        ]
        return await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)
    
    if action == "set_log":
        context.user_data["state"] = "wait_log"
        return await q.edit_message_text("📋 أرسل يوزر قناة اللوج (@channel):")
    
    if action == "clear_log":
        data["log_channel"] = None
        save_data(data)
        return await q.answer("✅ تم الإزالة", show_alert=True)
    
    # ===== مسح القنوات =====
    if action == "clear_channels":
        kb = [
            [InlineKeyboardButton("✅ نعم، احذف الكل", callback_data="confirm_clear")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="home")],
        ]
        return await q.edit_message_text("⚠️ هل أنت متأكد من حذف جميع القنوات؟", reply_markup=InlineKeyboardMarkup(kb))
    
    if action == "confirm_clear":
        data["channels"] = []
        save_data(data)
        await q.answer("✅ تم مسح جميع القنوات", show_alert=True)
        return await show_main_menu(update, context)

# ============================================================
# ============ قوائم فرعية ============
# ============================================================
async def show_channels_menu(update, context):
    q = update.callback_query
    data = load_data()
    chs = data["channels"]
    txt = f"📢 <b>قنوات النشر</b> ({len(chs)})\n\n"
    txt += "\n".join([f"• @{c}" for c in chs]) if chs else "لا توجد قنوات"
    kb = [
        [InlineKeyboardButton("➕ إضافة قناة", callback_data="add_channel")],
        [InlineKeyboardButton("🗑️ حذف قناة", callback_data="del_channel_menu")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
    ]
    await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)

async def show_forced_menu(update, context):
    q = update.callback_query
    data = load_data()
    chs = data["forced_channels"]
    txt = f"🔒 <b>الاشتراك الإجباري</b> ({len(chs)})\n\n"
    txt += "\n".join([f"• @{c}" for c in chs]) if chs else "لا توجد قنوات"
    kb = [
        [InlineKeyboardButton("➕ إضافة", callback_data="add_forced")],
        [InlineKeyboardButton("🗑️ حذف", callback_data="del_forced_menu")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="home")],
    ]
    await q.edit_message_text(txt, reply_markup=InlineKeyboardMarkup(kb), parse_mode=ParseMode.HTML)

# ============================================================
# ============ معالج الرسائل ============
# ============================================================
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    data = load_data()
    
    if not is_admin(user.id, data):
        return
    
    if rate_limited(user.id):
        return await update.message.reply_text("⏳ انتظر قليلاً...")
    
    state = context.user_data.get("state")
    text = update.message.text or ""
    
    # ===== الحالات =====
    if state == "wait_channel":
        ch = clean_username(text)
        if not ch:
            return await update.message.reply_text("❌ يوزر غير صالح")
        if ch in data["channels"]:
            return await update.message.reply_text(f"⚠️ @{ch} موجودة مسبقاً")
        data["channels"].append(ch)
        save_data(data)
        context.user_data["state"] = None
        return await update.message.reply_text(f"✅ تم إضافة @{ch}")
    
    if state == "wait_forced":
        ch = clean_username(text)
        if not ch:
            return await update.message.reply_text("❌ يوزر غير صالح")
        if ch not in data["forced_channels"]:
            data["forced_channels"].append(ch)
            save_data(data)
        context.user_data["state"] = None
        return await update.message.reply_text(f"✅ تم إضافة الاشتراك الإجباري @{ch}")
    
    if state == "wait_watermark":
        data["watermark"] = text.strip()
        save_data(data)
        context.user_data["state"] = None
        return await update.message.reply_text(f"✅ العلامة: {text}")
    
    if state == "wait_signature":
        data["signature"] = text.strip()
        save_data(data)
        context.user_data["state"] = None
        return await update.message.reply_text(f"✅ التوقيع: {text}")
    
    if state == "wait_admin":
        try:
            aid = int(text.strip())
            if aid not in data["admins"]:
                data["admins"].append(aid)
                save_data(data)
            context.user_data["state"] = None
            return await update.message.reply_text(f"✅ تم إضافة الأدمن {aid}")
        except:
            return await update.message.reply_text("❌ ID غير صالح")
    
    if state == "wait_word":
        w = text.strip().lower()
        if w and w not in data["blacklist_words"]:
            data["blacklist_words"].append(w)
            save_data(data)
        context.user_data["state"] = None
        return await update.message.reply_text(f"✅ تم إضافة الكلمة: {w}")
    
    if state == "wait_delay":
        try:
            data["delay_between_channels"] = float(text.strip())
            save_data(data)
            context.user_data["state"] = None
            return await update.message.reply_text(f"✅ التأخير: {data['delay_between_channels']}s")
        except:
            return await update.message.reply_text("❌ رقم غير صالح")
    
    if state == "wait_autodelete":
        try:
            data["auto_delete_after"] = int(text.strip())
            save_data(data)
            context.user_data["state"] = None
            return await update.message.reply_text(f"✅ الحذف التلقائي: {data['auto_delete_after']}s")
        except:
            return await update.message.reply_text("❌ رقم غير صالح")
    
    if state == "wait_log":
        ch = clean_username(text)
        data["log_channel"] = ch
        save_data(data)
        context.user_data["state"] = None
        return await update.message.reply_text(f"✅ قناة اللوج: @{ch}")
    
    # ===== حفظ ونشر الرسالة =====
    # فحص الكلمات الممنوعة
    for word in data.get("blacklist_words", []):
        if word in text.lower():
            return await update.message.reply_text(f"⛔ الرسالة تحتوي كلمة ممنوعة: {word}")
    
    # بناء الرسالة
    msg_data = {
        "text": add_signature(replace_links(text, data), data) if text else None,
        "caption": None,
        "photo": None,
        "video": None,
        "document": None,
        "audio": None,
    }
    
    if update.message.photo:
        msg_data["photo"] = update.message.photo[-1].file_id
        msg_data["caption"] = add_signature(replace_links(update.message.caption or "", data), data)
    elif update.message.video:
        msg_data["video"] = update.message.video.file_id
        msg_data["caption"] = add_signature(replace_links(update.message.caption or "", data), data)
    elif update.message.document:
        msg_data["document"] = update.message.document.file_id
        msg_data["caption"] = add_signature(replace_links(update.message.caption or "", data), data)
    elif update.message.audio:
        msg_data["audio"] = update.message.audio.file_id
        msg_data["caption"] = add_signature(replace_links(update.message.caption or "", data), data)
    
    data["last_message"] = msg_data
    data["stats"]["total_posts"] += 1
    save_data(data)
    
    # نشر
    if not data["channels"]:
        return await update.message.reply_text("⚠️ لا توجد قنوات. أضف قناة أولاً.")
    
    status_msg = await update.message.reply_text("⏳ جاري النشر...")
    ok, fail, errs = await publish_to_all(context, msg_data, data)
    
    txt = f"✅ <b>تم النشر</b>\n\n✔️ نجح: <b>{ok}</b>\n❌ فشل: <b>{fail}</b>"
    if errs:
        txt += "\n\n<b>الأخطاء:</b>\n" + "\n".join(errs[:5])
    
    await status_msg.edit_text(txt, parse_mode=ParseMode.HTML)
    
    # لوج
    if data.get("log_channel"):
        try:
            await context.bot.send_message(
                f"@{data['log_channel']}",
                f"📝 <b>منشور جديد</b>\n"
                f"✅ نجح: {ok} | ❌ فشل: {fail}\n"
                f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                parse_mode=ParseMode.HTML
            )
        except:
            pass

# ============================================================
# ============ أوامر إضافية ============
# ============================================================
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["state"] = None
    await update.message.reply_text("✅ تم الإلغاء")

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (
        "📖 <b>الأوامر المتاحة</b>\n\n"
        "/start - لوحة التحكم\n"
        "/help - المساعدة\n"
        "/cancel - إلغاء العملية\n"
        "/channels - عرض القنوات\n"
        "/stats - الإحصائيات\n"
        "/ping - اختبار السرعة\n"
        "/backup - نسخة احتياطية\n"
    )
    await update.message.reply_text(txt, parse_mode=ParseMode.HTML)

async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t = time.time()
    m = await update.message.reply_text("🏓...")
    delta = (time.time() - t) * 1000
    await m.edit_text(f"🏓 <b>Pong!</b>\n⚡ {delta:.2f}ms", parse_mode=ParseMode.HTML)

async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id, load_data()):
        return
    if DATA_FILE.exists():
        await update.message.reply_document(
            document=DATA_FILE.open("rb"),
            filename=f"backup_{datetime.now().strftime('%Y%m%d_%H%M')}.json",
            caption="📦 نسخة احتياطية"
        )

async def cmd_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = load_data()
    if not is_admin(update.effective_user.id, data):
        return
    chs = "\n".join([f"• @{c}" for c in data["channels"]]) or "لا توجد"
    await update.message.reply_text(f"📢 <b>القنوات:</b>\n{chs}", parse_mode=ParseMode.HTML)

async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id, load_data()):
        return
    s = load_data()["stats"]
    await update.message.reply_text(
        f"📊 منشورات: {s['total_posts']}\n✅ {s['success']}\n❌ {s['failed']}",
        parse_mode=ParseMode.HTML
    )

# ============================================================
# ============ مهام مجدولة ============
# ============================================================
async def scheduled_job(context: ContextTypes.DEFAULT_TYPE):
    """فحص المنشورات المجدولة كل دقيقة"""
    data = load_data()
    now = datetime.now()
    for post in list(data.get("scheduled_posts", [])):
        try:
            post_time = datetime.fromisoformat(post["time"])
            if post_time <= now:
                await publish_to_all(context, post["message"], data)
                data["scheduled_posts"].remove(post)
                save_data(data)
        except Exception as e:
            logger.error(f"خطأ في المنشور المجدول: {e}")

async def daily_report_job(context: ContextTypes.DEFAULT_TYPE):
    """تقرير يومي للأدمن"""
    data = load_data()
    if not data.get("daily_report"):
        return
    try:
        await context.bot.send_message(
            ADMIN_ID,
            f"📊 <b>التقرير اليومي</b>\n\n"
            f"📨 منشورات: {data['stats']['total_posts']}\n"
            f"✅ نجح: {data['stats']['success']}\n"
            f"❌ فشل: {data['stats']['failed']}\n"
            f"📢 قنوات: {len(data['channels'])}\n"
            f"🕐 {datetime.now().strftime('%Y-%m-%d %H:%M')}",
            parse_mode=ParseMode.HTML
        )
    except:
        pass

# ============================================================
# ============ خادم Ping ============
# ============================================================
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

class PingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"Bot is alive!")
    def log_message(self, *args): pass

def keep_alive():
    port = int(os.getenv("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), PingHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info(f"✅ Ping server on :{port}")

# ============================================================
# ============ تشغيل البوت ============
# ============================================================
async def post_init(app: Application):
    """إعداد الأوامر عند التشغيل"""
    commands = [
        BotCommand("start", "لوحة التحكم"),
        BotCommand("help", "المساعدة"),
        BotCommand("cancel", "إلغاء"),
        BotCommand("channels", "القنوات"),
        BotCommand("stats", "الإحصائيات"),
        BotCommand("ping", "اختبار"),
    ]
    try:
        await app.bot.set_my_commands(commands, scope=BotCommandScopeChat(ADMIN_ID))
    except Exception as e:
        logger.warning(f"فشل تعيين الأوامر: {e}")
    logger.info("✅ البوت جاهز!")

def main():
    if not BOT_TOKEN or BOT_TOKEN == "ضع_التوكن_هنا":
        logger.error("❌ ضع BOT_TOKEN في متغيرات البيئة!")
        return
    
    keep_alive()
    
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    
    # الأوامر
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("admin", start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("channels", cmd_channels))
    app.add_handler(CommandHandler("stats", cmd_stats))
    
    # الأزرار والرسائل
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_message))
    
    # المهام المجدولة
    if app.job_queue:
        app.job_queue.run_repeating(scheduled_job, interval=60, first=10)
        app.job_queue.run_daily(daily_report_job, time=datetime.strptime("20:00", "%H:%M").time())
    
    PORT = int(os.getenv("PORT", 8080))
    WEBHOOK_URL = os.getenv("WEBHOOK_URL", "").strip()
    
    logger.info("🚀 تشغيل البوت...")
    
    if WEBHOOK_URL:
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path=BOT_TOKEN,
            webhook_url=f"{WEBHOOK_URL.rstrip('/')}/{BOT_TOKEN}",
            drop_pending_updates=True,
        )
    else:
        app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
