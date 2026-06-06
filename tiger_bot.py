"""
سورس تايجر (Tiger Bot) - النسخة النهائية الكاملة لـ Render.com
يشمل: نظام رتب كامل، همسة، كشف، ايدي، حماية، كابتشا + Flask health check
"""

import sqlite3
import time
import asyncio
import random
import os
from threading import Thread
from datetime import datetime
from flask import Flask
from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from pyrogram.enums import ChatMemberStatus

# ==================== أدخل بياناتك هنا ====================
API_ID = 14071853               # ضع API_ID من my.telegram.org
API_HASH = "dfdc2626e0d47b35d22573e36cb53b0e"           # ضع API_HASH
BOT_TOKEN = "8610391591:AAGh137gCBLk3ZekCyoFNyp6r_TLnVpI4Aw"          # توكن البوت من @BotFather
DEVELOPER_ID = 6068350974         # معرفك الرقمي (من @userinfobot)
# =========================================================

DB_FILE = "tiger_bot.db"
app = Client("tiger_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

# إعدادات الرتب
RANK_CONFIG = {
    7: "مطور أساسي",
    6: "مطور ثانوي",
    5: "ادمن",
    4: "مدير",
    3: "مشرف",
    2: "منسق",
    1: "منظم همسات",
    0: "عضو شرف",
    -1: "عضو عادي"
}

# ------------------- دوال قاعدة البيانات -------------------
def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER, group_id INTEGER,
                    reputation INTEGER DEFAULT 100, warnings INTEGER DEFAULT 0, joined_at INTEGER,
                    PRIMARY KEY (user_id, group_id)
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS group_settings (
                    group_id INTEGER PRIMARY KEY,
                    adaptive_mode INTEGER DEFAULT 1,
                    spam_sensitivity INTEGER DEFAULT 3,
                    welcome_msg TEXT DEFAULT "أهلاً بك {user} 🙋‍♂️\nنقاط سمعتك: {reputation}"
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS captcha_pending (
                    user_id INTEGER, group_id INTEGER,
                    expected_emoji TEXT, timestamp INTEGER, message_id INTEGER
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS whispers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_user INTEGER, to_user INTEGER, group_id INTEGER,
                    message TEXT, timestamp INTEGER, is_read INTEGER DEFAULT 0, is_deleted INTEGER DEFAULT 0
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS group_roles (
                    group_id INTEGER, user_id INTEGER, rank INTEGER,
                    PRIMARY KEY (group_id, user_id)
                )''')
    c.execute('''CREATE TABLE IF NOT EXISTS whisper_organizers (
                    group_id INTEGER, user_id INTEGER,
                    PRIMARY KEY (group_id, user_id)
                )''')
    conn.commit()
    conn.close()

def get_reputation(user_id, group_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT reputation FROM users WHERE user_id=? AND group_id=?", (user_id, group_id))
    row = c.fetchone()
    conn.close()
    return row[0] if row else 100

def update_reputation(user_id, group_id, delta):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO users (user_id, group_id, joined_at, reputation) VALUES (?, ?, ?, 100)",
              (user_id, group_id, int(time.time())))
    c.execute("UPDATE users SET reputation = MAX(0, MIN(200, reputation + ?)) WHERE user_id=? AND group_id=?", 
              (delta, user_id, group_id))
    conn.commit()
    conn.close()

def add_warning(user_id, group_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("UPDATE users SET warnings = warnings + 1 WHERE user_id=? AND group_id=?", (user_id, group_id))
    c.execute("SELECT warnings FROM users WHERE user_id=? AND group_id=?", (user_id, group_id))
    warnings = c.fetchone()[0]
    if warnings >= 5:
        c.execute("DELETE FROM users WHERE user_id=? AND group_id=?", (user_id, group_id))
        conn.commit()
        conn.close()
        return "ban"
    conn.commit()
    conn.close()
    return "warn"

def get_setting(group_id, key):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(f"SELECT {key} FROM group_settings WHERE group_id=?", (group_id,))
    row = c.fetchone()
    conn.close()
    if row:
        return row[0]
    return 1 if key == "adaptive_mode" else (3 if key == "spam_sensitivity" else "أهلاً بك {user} 🙋‍♂️\nنقاط سمعتك: {reputation}")

def set_setting(group_id, key, value):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO group_settings (group_id) VALUES (?)", (group_id,))
    c.execute(f"UPDATE group_settings SET {key}=? WHERE group_id=?", (value, group_id))
    conn.commit()
    conn.close()

def get_user_rank(group_id, user_id):
    if user_id == DEVELOPER_ID:
        return 7
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT rank FROM group_roles WHERE group_id=? AND user_id=?", (group_id, user_id))
    row = c.fetchone()
    conn.close()
    return row[0] if row else -1

def set_user_rank(group_id, user_id, rank):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR REPLACE INTO group_roles (group_id, user_id, rank) VALUES (?, ?, ?)", (group_id, user_id, rank))
    conn.commit()
    conn.close()

def remove_user_rank(group_id, user_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM group_roles WHERE group_id=? AND user_id=?", (group_id, user_id))
    conn.commit()
    conn.close()

def get_rank_name(rank):
    return RANK_CONFIG.get(rank, "عضو عادي")

def is_whisper_organizer(group_id, user_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT 1 FROM whisper_organizers WHERE group_id=? AND user_id=?", (group_id, user_id))
    row = c.fetchone()
    conn.close()
    return row is not None

def add_whisper_organizer(group_id, user_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT OR IGNORE INTO whisper_organizers (group_id, user_id) VALUES (?, ?)", (group_id, user_id))
    conn.commit()
    conn.close()

def remove_whisper_organizer(group_id, user_id):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("DELETE FROM whisper_organizers WHERE group_id=? AND user_id=?", (group_id, user_id))
    conn.commit()
    conn.close()

def requires_rank(required_rank):
    def decorator(func):
        async def wrapper(client, message: Message):
            user_rank = get_user_rank(message.chat.id, message.from_user.id)
            if user_rank == 7 or user_rank <= required_rank:
                return await func(client, message)
            await message.reply_text(f"⛔ هذا الأمر يحتاج رتبة **{get_rank_name(required_rank)}** على الأقل.")
        return wrapper
    return decorator

def can_promote(executor_rank, target_rank):
    if executor_rank == 7: return True
    if executor_rank == 6: return target_rank >= 5
    if executor_rank == 5: return target_rank >= 4
    if executor_rank == 4: return target_rank >= 3
    if executor_rank == 3: return target_rank >= 2
    return False

# ------------------- أوامر الرتب -------------------
@app.on_message(filters.command("رفع مطور ثانوي") & filters.group)
@requires_rank(6)
async def promote_secondary(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    if message.from_user.id != DEVELOPER_ID:
        return await message.reply_text("للمطور الأساسي فقط.")
    target = message.reply_to_message.from_user
    set_user_rank(message.chat.id, target.id, 6)
    await message.reply_text(f"✅ تم رفع {target.mention} إلى **مطور ثانوي**.")

@app.on_message(filters.command("تنزيل مطور ثانوي") & filters.group)
@requires_rank(6)
async def demote_secondary(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    if message.from_user.id != DEVELOPER_ID:
        return await message.reply_text("للمطور الأساسي فقط.")
    target = message.reply_to_message.from_user
    if get_user_rank(message.chat.id, target.id) != 6:
        return await message.reply_text("ليس مطوراً ثانوياً.")
    remove_user_rank(message.chat.id, target.id)
    await message.reply_text(f"✅ تم تنزيل {target.mention}.")

@app.on_message(filters.command("رفع ادمن") & filters.group)
@requires_rank(6)
async def promote_admin(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    executor_rank = get_user_rank(message.chat.id, message.from_user.id)
    if not can_promote(executor_rank, 5):
        return await message.reply_text("صلاحياتك لا تكفي.")
    set_user_rank(message.chat.id, target.id, 5)
    await message.reply_text(f"✅ تم رفع {target.mention} إلى **ادمن**.")

@app.on_message(filters.command("تنزيل ادمن") & filters.group)
@requires_rank(6)
async def demote_admin(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    if get_user_rank(message.chat.id, target.id) != 5:
        return await message.reply_text("ليس ادمن.")
    remove_user_rank(message.chat.id, target.id)
    await message.reply_text(f"✅ تم تنزيل {target.mention}.")

@app.on_message(filters.command("رفع مدير") & filters.group)
@requires_rank(5)
async def promote_manager(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    executor_rank = get_user_rank(message.chat.id, message.from_user.id)
    if not can_promote(executor_rank, 4):
        return await message.reply_text("صلاحياتك لا تكفي.")
    set_user_rank(message.chat.id, target.id, 4)
    await message.reply_text(f"✅ تم رفع {target.mention} إلى **مدير**.")

@app.on_message(filters.command("تنزيل مدير") & filters.group)
@requires_rank(5)
async def demote_manager(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    if get_user_rank(message.chat.id, target.id) != 4:
        return await message.reply_text("ليس مديراً.")
    remove_user_rank(message.chat.id, target.id)
    await message.reply_text(f"✅ تم تنزيل {target.mention}.")

@app.on_message(filters.command("رفع مشرف") & filters.group)
@requires_rank(4)
async def promote_supervisor(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    executor_rank = get_user_rank(message.chat.id, message.from_user.id)
    if not can_promote(executor_rank, 3):
        return await message.reply_text("صلاحياتك لا تكفي.")
    set_user_rank(message.chat.id, target.id, 3)
    await message.reply_text(f"✅ تم رفع {target.mention} إلى **مشرف**.")

@app.on_message(filters.command("تنزيل مشرف") & filters.group)
@requires_rank(4)
async def demote_supervisor(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    if get_user_rank(message.chat.id, target.id) != 3:
        return await message.reply_text("ليس مشرفاً.")
    remove_user_rank(message.chat.id, target.id)
    await message.reply_text(f"✅ تم تنزيل {target.mention}.")

@app.on_message(filters.command("رفع منسق") & filters.group)
@requires_rank(3)
async def promote_coordinator(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    executor_rank = get_user_rank(message.chat.id, message.from_user.id)
    if not can_promote(executor_rank, 2):
        return await message.reply_text("صلاحياتك لا تكفي.")
    set_user_rank(message.chat.id, target.id, 2)
    await message.reply_text(f"✅ تم رفع {target.mention} إلى **منسق**.")

@app.on_message(filters.command("تنزيل منسق") & filters.group)
@requires_rank(3)
async def demote_coordinator(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    if get_user_rank(message.chat.id, target.id) != 2:
        return await message.reply_text("ليس منسقاً.")
    remove_user_rank(message.chat.id, target.id)
    await message.reply_text(f"✅ تم تنزيل {target.mention}.")

@app.on_message(filters.command("رفع مميز") & filters.group)
@requires_rank(4)
async def promote_featured(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    set_user_rank(message.chat.id, target.id, 0)
    await message.reply_text(f"✅ تم رفع {target.mention} إلى **عضو شرف** 🏅.")

@app.on_message(filters.command("تنزيل مميز") & filters.group)
@requires_rank(4)
async def demote_featured(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    target = message.reply_to_message.from_user
    if get_user_rank(message.chat.id, target.id) != 0:
        return await message.reply_text("ليس عضو شرف.")
    remove_user_rank(message.chat.id, target.id)
    await message.reply_text(f"✅ تم تنزيل {target.mention}.")

@app.on_message(filters.command("رفع رتبة منظم_همسات") & filters.group)
@requires_rank(2)
async def promote_whisper_org(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    add_whisper_organizer(message.chat.id, message.reply_to_message.from_user.id)
    await message.reply_text(f"✅ تم رفع {message.reply_to_message.from_user.mention} إلى **منظم همسات**.")

@app.on_message(filters.command("تنزيل رتبة منظم_همسات") & filters.group)
@requires_rank(2)
async def demote_whisper_org(client, message):
    if not message.reply_to_message:
        return await message.reply_text("رد على العضو.")
    remove_whisper_organizer(message.chat.id, message.reply_to_message.from_user.id)
    await message.reply_text(f"✅ تم تنزيل {message.reply_to_message.from_user.mention}.")

# ------------------- ميزة الأيدي والكشف (للجميع) -------------------
@app.on_message(filters.command(["ايدي", "id"]) & filters.group)
async def id_command(client, message):
    target = message.reply_to_message.from_user if message.reply_to_message else message.from_user
    txt = f"🆔 **المعرف الرقمي** لـ {target.mention}:\n`{target.id}`"
    if target.username:
        txt += f"\n📡 **اليوزر:** @{target.username}"
    await message.reply_text(txt)

@app.on_message(filters.command(["كشف", "info"]) & filters.group)
async def info_command(client, message):
    target = message.reply_to_message.from_user if message.reply_to_message else message.from_user
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT reputation, warnings, joined_at FROM users WHERE user_id=? AND group_id=?", (target.id, message.chat.id))
    row = c.fetchone()
    conn.close()
    if row:
        rep, warns, joined = row
        joined_date = datetime.fromtimestamp(joined).strftime("%Y-%m-%d %H:%M:%S") if joined else "غير معروف"
    else:
        rep, warns, joined_date = 100, 0, "لم يسجل بعد"
    rank = get_user_rank(message.chat.id, target.id)
    rank_name = get_rank_name(rank) if rank != -1 else "عضو عادي"
    wo = "✅" if is_whisper_organizer(message.chat.id, target.id) else "❌"
    txt = f"""📋 **معلومات العضو** {target.mention}
👤 **الرتبة:** {rank_name}
⭐ **السمعة:** {rep}/200
⚠️ **التحذيرات:** {warns}/5
📅 **تاريخ الانضمام:** {joined_date}
🎧 **منظم همسات:** {wo}
🆔 **المعرف:** `{target.id}`"""
    if target.username:
        txt += f"\n📡 **اليوزر:** @{target.username}"
    await message.reply_text(txt)

# ------------------- الهمسة -------------------
@app.on_message(filters.command("همس") & filters.group)
async def whisper_cmd(client, message):
    if len(message.command) < 3:
        return await message.reply_text("📝 الطريقة: `/همس @username النص`")
    try:
        target = await client.get_users(message.command[1])
        text = " ".join(message.command[2:])
    except:
        return await message.reply_text("❌ ما ألقيت المستخدم.")
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("INSERT INTO whispers (from_user, to_user, group_id, message, timestamp) VALUES (?, ?, ?, ?, ?)",
              (message.from_user.id, target.id, message.chat.id, text, int(time.time())))
    wid = c.lastrowid
    conn.commit()
    conn.close()
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("🔒 شوف الهمسة", callback_data=f"show_w_{wid}_{target.id}")]])
    await message.reply_text(f"🤫 {message.from_user.mention} همس لـ {target.mention}", reply_markup=keyboard)

@app.on_callback_query(filters.regex("^show_w_"))
async def show_whisper_cb(client, callback_query):
    parts = callback_query.data.split("_")
    wid = int(parts[2])
    target_id = int(parts[3])
    uid = callback_query.from_user.id
    gid = callback_query.message.chat.id
    if uid != target_id and not is_whisper_organizer(gid, uid):
        return await callback_query.answer("⛔ ما لك صلاحية.", True)
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("SELECT from_user, message FROM whispers WHERE id=?", (wid,))
    row = c.fetchone()
    conn.close()
    if row:
        await callback_query.answer("📬 الهمسة:", show_alert=True)
        await client.send_message(uid, f"📩 همسة من {row[0]}:\n\n{row[1]}")
    else:
        await callback_query.answer("الهمسة غير موجودة.", True)

# ------------------- الكابتشا والترحيب -------------------
@app.on_message(filters.group & filters.new_chat_members)
async def welcome_captcha(client, message):
    for member in message.new_chat_members:
        if member.id == (await client.get_me()).id:
            init_db()
            await message.reply_text("✅ تايجر شغال. استخدم `/اللوحة` للإعدادات.")
            return
        correct = "🐱"
        emojis = ["🐱", "🐶", "🐭", "🐹"]
        random.shuffle(emojis)
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(e, callback_data=f"captcha_{correct}_{member.id}_{e}") for e in emojis]])
        await message.reply_text(f"🔐 أهلاً {member.mention}! اختار {correct}", reply_markup=keyboard)

@app.on_callback_query(filters.regex("^captcha_"))
async def captcha_answer(client, callback_query):
    parts = callback_query.data.split("_")
    correct = parts[1]
    target = int(parts[2])
    chosen = parts[3]
    uid = callback_query.from_user.id
    if uid != target:
        return await callback_query.answer("مو إلك.", True)
    if chosen == correct:
        await callback_query.message.edit_text("✅ تم التحقق! أهلاً بك.")
        await callback_query.answer("مرحباً")
    else:
        await callback_query.answer("❌ غلط.", True)
        try:
            await callback_query.message.chat.ban_member(target)
            await callback_query.message.edit_text(f"🚫 {callback_query.from_user.mention} انحظر.")
        except:
            pass

# ------------------- مكافحة السبام والهجمات -------------------
spam_tracker = {}
coordinated_tracker = {}

@app.on_message(filters.group & filters.text & ~filters.command([
    "اللوحة", "همس", "رفع مطور ثانوي", "تنزيل مطور ثانوي",
    "رفع ادمن", "تنزيل ادمن", "رفع مدير", "تنزيل مدير",
    "رفع مشرف", "تنزيل مشرف", "رفع منسق", "تنزيل منسق",
    "رفع مميز", "تنزيل مميز", "رفع رتبة منظم_همسات", "تنزيل رتبة منظم_همسات",
    "ايدي", "id", "كشف", "info", "start"
]))
async def antispam(client, message):
    uid = message.from_user.id
    gid = message.chat.id
    now = time.time()
    if gid not in spam_tracker:
        spam_tracker[gid] = {}
    if uid not in spam_tracker[gid]:
        spam_tracker[gid][uid] = []
    spam_tracker[gid][uid] = [t for t in spam_tracker[gid][uid] if now - t < 5]
    spam_tracker[gid][uid].append(now)
    limit = 4 - get_setting(gid, "spam_sensitivity")
    if len(spam_tracker[gid][uid]) > limit:
        rep = get_reputation(uid, gid)
        if rep < 30:
            await client.ban_chat_member(gid, uid)
            await message.reply_text(f"🚫 حظر {message.from_user.mention} (سمعة واطية)")
        else:
            res = add_warning(uid, gid)
            if res == "ban":
                await client.ban_chat_member(gid, uid)
                await message.reply_text(f"🚫 حظر {message.from_user.mention} بعد 5 تحذيرات.")
            else:
                update_reputation(uid, gid, -10)
                await client.restrict_chat_member(gid, uid, privileges=None, until_date=int(now+300))
                await message.reply_text(f"⚠️ {message.from_user.mention} انكتم 5 دقايق. سمعته: {get_reputation(uid, gid)}")
        return
    # هجمات منسقة
    if gid not in coordinated_tracker:
        coordinated_tracker[gid] = {}
    if message.text not in coordinated_tracker[gid]:
        coordinated_tracker[gid][message.text] = []
    coordinated_tracker[gid][message.text].append((uid, now))
    coordinated_tracker[gid][message.text] = [(u, t) for u, t in coordinated_tracker[gid][message.text] if now - t < 10]
    if len(set(u for u, _ in coordinated_tracker[gid][message.text])) >= 3:
        admins = [m.user.id async for m in client.get_chat_members(gid, filter="administrators")]
        for a in admins:
            await client.send_message(a, f"⚠️ هجوم منسق\nالنص: `{message.text}`")
        coordinated_tracker[gid][message.text] = []
    if random.randint(1, 5) == 1:
        update_reputation(uid, gid, 1)

# ------------------- لوحة التحكم -------------------
@app.on_message(filters.command("اللوحة") & filters.group)
@requires_rank(5)
async def panel(client, message):
    keyboard = [
        [InlineKeyboardButton("⚙️ الإعدادات", callback_data="settings")],
        [InlineKeyboardButton("📊 الإحصائيات", callback_data="stats")],
        [InlineKeyboardButton("🔄 وضع التكيف", callback_data="adaptive_toggle")]
    ]
    if get_user_rank(message.chat.id, message.from_user.id) <= 4:
        keyboard.append([InlineKeyboardButton("👥 همسات", callback_data="role_menu")])
    await message.reply_text("🎛 لوحة التحكم", reply_markup=InlineKeyboardMarkup(keyboard))

@app.on_callback_query()
async def panel_cb(client, cb):
    data = cb.data
    gid = cb.message.chat.id
    if data == "settings":
        sens = get_setting(gid, "spam_sensitivity")
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"🔊 حساسية ({sens})", callback_data="sens")],
            [InlineKeyboardButton("📝 ترحيب", callback_data="welcome")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="back")]
        ])
        await cb.message.edit_text("⚙️ الإعدادات", reply_markup=kb)
    elif data == "sens":
        new = 1 if get_setting(gid, "spam_sensitivity") == 3 else 3
        set_setting(gid, "spam_sensitivity", new)
        await cb.answer(f"الحساسية صارت {new}")
        await panel(client, cb.message)
    elif data == "welcome":
        await cb.message.edit_text("أرسل رسالة الترحيب الجديدة.\nاستخدم {user} و {reputation}")
    elif data == "adaptive_toggle":
        mode = get_setting(gid, "adaptive_mode")
        new_mode = 0 if mode else 1
        set_setting(gid, "adaptive_mode", new_mode)
        await cb.answer(f"التكيف {'مفعل' if new_mode else 'معطل'}")
        await panel(client, cb.message)
    elif data == "stats":
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        c.execute("SELECT COUNT(*) FROM users WHERE group_id=?", (gid,))
        total = c.fetchone()[0]
        c.execute("SELECT AVG(reputation) FROM users WHERE group_id=?", (gid,))
        avg = c.fetchone()[0] or 100
        conn.close()
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔙", callback_data="back")]])
        await cb.message.edit_text(f"📊 إحصائيات\n👥 الأعضاء: {total}\n⭐ السمعة: {avg:.1f}", reply_markup=kb)
    elif data == "role_menu":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ رفع منظم همسات", callback_data="add_wo")],
            [InlineKeyboardButton("➖ تنزيل منظم همسات", callback_data="remove_wo")],
            [InlineKeyboardButton("🔙", callback_data="back")]
        ])
        await cb.message.edit_text("إدارة منظمي الهمسات", reply_markup=kb)
    elif data == "add_wo":
        await cb.message.edit_text("رد على العضو وأرسل /رفع رتبة منظم_همسات")
    elif data == "remove_wo":
        await cb.message.edit_text("رد على العضو وأرسل /تنزيل رتبة منظم_همسات")
    elif data == "back":
        await panel(client, cb.message)
    await cb.answer()

@app.on_message(filters.command("start") & filters.private)
async def start_cmd(client, message):
    await message.reply_text("🐯 سورس تايجر شغال.\nأضفني لمجموعتك كأدمن.")

# ------------------- Flask health check (لـ Render) -------------------
def run_flask():
    flask_app = Flask(__name__)
    @flask_app.route('/')
    @flask_app.route('/health')
    def health():
        return "Bot is running", 200
    port = int(os.environ.get("PORT", 8080))
    flask_app.run(host='0.0.0.0', port=port)

# ------------------- تشغيل البوت مع Flask -------------------
if __name__ == "__main__":
    init_db()
    Thread(target=run_flask).start()
    print("🐯 تايجر شغال...")
    app.run()