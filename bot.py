import os
import re
import time
import fcntl
import sqlite3
import secrets
import string
import threading
from datetime import datetime
import telebot
from telebot import types
from flask import Flask, request, jsonify, send_file

# ═══════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9089192142:AAFKcAX0sazolrOVKmgP_x-eckNd7hUWeko")
ADMIN_ID = int(os.environ.get("ADMIN_ID", "7586962564"))
MASTER_PASSWORD = os.environ.get("MASTER_PASSWORD", "17779544978")

CHANNELS = [
    {"username": "@unknownapps1", "url": "https://t.me/unknownapps1", "name": "Unknown Apps 1"},
    {"username": "@neo_x_club_officiall", "url": "https://t.me/neo_x_club_officiall", "name": "Neo X Club Official"}
]

WEBAPP_BASE_URL = (
    os.environ.get("WEBAPP_BASE_URL")
    or os.environ.get("RENDER_EXTERNAL_URL")
    or "https://your-service-name.onrender.com"
).rstrip("/")

PORT = int(os.environ.get("PORT", 10000))

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML")
app = Flask(__name__)

# ═══════════════════════════════════════════════════════════
# DATABASE SETUP (SQLite)
# ═══════════════════════════════════════════════════════════
DB_PATH = os.environ.get("DB_PATH", "aurix_bot.db")

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            full_name TEXT,
            username TEXT,
            verified INTEGER DEFAULT 0,
            used_password TEXT,
            expires_at INTEGER DEFAULT NULL,
            ip_address TEXT DEFAULT 'Pending',
            device_id TEXT DEFAULT 'Pending',
            user_agent TEXT DEFAULT 'Unknown',
            first_seen INTEGER,
            alert_sent INTEGER DEFAULT 0,
            is_banned INTEGER DEFAULT 0
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS passwords (
            code TEXT PRIMARY KEY,
            expires_at INTEGER DEFAULT NULL,
            created_at INTEGER,
            used_count INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()

init_db()

# ═══════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════
user_states = {}

def generate_aurix_password():
    chars = string.ascii_lowercase + string.digits
    rand_part = ''.join(secrets.choice(chars) for _ in range(8))
    return f"aurix-{rand_part}"

def format_expiry(ts):
    if ts is None:
        return "Lifetime (Unlimited)"
    dt = datetime.fromtimestamp(ts)
    return dt.strftime("%Y-%m-%d %H:%M:%S")

def check_channels_joined(user_id):
    not_joined = []
    for ch in CHANNELS:
        try:
            member = bot.get_chat_member(ch["username"], user_id)
            if member.status not in ["member", "administrator", "creator"]:
                not_joined.append(ch)
        except Exception:
            not_joined.append(ch)
    return not_joined

def is_user_access_valid(user_row):
    if not user_row or user_row["verified"] != 1 or user_row["is_banned"] == 1:
        return False
    exp = user_row["expires_at"]
    if exp is not None and int(time.time()) > exp:
        conn = get_db()
        conn.execute("UPDATE users SET verified = 0 WHERE user_id = ?", (user_row["user_id"],))
        conn.commit()
        conn.close()
        return False
    return True

def get_join_markup():
    markup = types.InlineKeyboardMarkup(row_width=1)
    for ch in CHANNELS:
        markup.add(types.InlineKeyboardButton(f"📢 Join {ch['name']}", url=ch["url"]))
    markup.add(types.InlineKeyboardButton("✅ Joined! Verify Now", callback_data="check_join"))
    return markup

def get_webapp_markup(user_id):
    markup = types.InlineKeyboardMarkup()
    webapp_url = f"{WEBAPP_BASE_URL}/app?uid={user_id}"
    web_info = types.WebAppInfo(url=webapp_url)
    markup.add(types.InlineKeyboardButton("🚀 OPEN AURIX VIP PANEL", web_app=web_info))
    return markup

def send_admin_new_user_alert(user_id, full_name, username, ip_addr, device_id, user_agent, used_pass):
    caption = (
        f"🚨 <b>NEW VIP USER CONNECTED!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>Name:</b> {full_name}\n"
        f"🔗 <b>Username:</b> @{username if username else 'N/A'}\n"
        f"🆔 <b>User ID:</b> <code>{user_id}</code>\n"
        f"🔑 <b>Password Used:</b> <code>{used_pass}</code>\n"
        f"🌐 <b>IP Address:</b> <code>{ip_addr}</code>\n"
        f"📱 <b>Device ID:</b> <code>{device_id}</code>\n"
        f"🖥 <b>Device Info:</b> <code>{user_agent[:120]}</code>\n"
        f"⏰ <b>Time:</b> {datetime.now().strftime('%Y-%m-%d %I:%M:%S %p')}\n"
        f"━━━━━━━━━━━━━━━━━━━━"
    )
    try:
        photos = bot.get_user_profile_photos(user_id, limit=1)
        if photos.total_count > 0:
            file_id = photos.photos[0][-1].file_id
            bot.send_photo(ADMIN_ID, file_id, caption=caption)
            return
    except Exception:
        pass
    bot.send_message(ADMIN_ID, caption)

# ═══════════════════════════════════════════════════════════
# TELEGRAM BOT HANDLERS
# ═══════════════════════════════════════════════════════════
@bot.message_handler(commands=["start"])
def handle_start(message):
    user_id = message.from_user.id
    full_name = f"{message.from_user.first_name or ''} {message.from_user.last_name or ''}".strip()
    username = message.from_user.username or ""

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not user:
        conn.execute(
            "INSERT INTO users (user_id, full_name, username, first_seen) VALUES (?, ?, ?, ?)",
            (user_id, full_name, username, int(time.time()))
        )
        conn.commit()
        user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    else:
        conn.execute("UPDATE users SET full_name = ?, username = ? WHERE user_id = ?", (full_name, username, user_id))
        conn.commit()
    conn.close()

    if user["is_banned"] == 1:
        bot.send_message(user_id, "🚫 <b>You are banned from using this VIP Panel.</b>")
        return

    not_joined = check_channels_joined(user_id)
    if not_joined:
        user_states.pop(user_id, None)
        bot.send_message(
            user_id,
            f"👋 স্বাগতম <b>{full_name}</b>!\n\n"
            f"🔒 <b>AURIX LEADER VIP PANEL</b> ব্যবহার করতে হলে প্রথমে নিচের সবগুলো চ্যানেলে জয়েন করতে হবে।\n\n"
            f"জয়েন করার পর <b>'✅ Joined! Verify Now'</b> বাটনে ক্লিক করুন:",
            reply_markup=get_join_markup()
        )
        return

    if is_user_access_valid(user):
        user_states.pop(user_id, None)
        exp_text = format_expiry(user["expires_at"])
        bot.send_message(
            user_id,
            f"✅ <b>Access Active!</b>\n"
            f"⏳ <b>Valid Until:</b> <code>{exp_text}</code>\n\n"
            f"নিচের বাটনে ক্লিক করে সরাসরি VIP হ্যাক প্যানেলে প্রবেশ করুন:",
            reply_markup=get_webapp_markup(user_id)
        )
        return

    user_states[user_id] = "AWAITING_PASSWORD"
    bot.send_message(
        user_id,
        "✅ <b>Channel Verification Complete!</b>\n\n"
        "🔐 এখন আপনার <b>VIP Access Password</b> টি লিখুন:\n"
        "<i>(পাসওয়ার্ড না থাকলে অ্যাডমিনের সাথে যোগাযোগ করুন)</i>"
    )

@bot.callback_query_handler(func=lambda call: call.data == "check_join")
def callback_check_join(call):
    user_id = call.from_user.id
    not_joined = check_channels_joined(user_id)
    if not_joined:
        bot.answer_callback_query(call.id, "❌ আপনি এখনো সব চ্যানেলে জয়েন করেননি!", show_alert=True)
        return

    bot.answer_callback_query(call.id, "✅ চ্যানেল ভেরিফাই সফল হয়েছে!")
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    conn.close()

    if is_user_access_valid(user):
        bot.edit_message_text(
            "✅ <b>Access Active!</b> নিচের বাটন থেকে সরাসরি প্যানেল ওপেন করুন:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=get_webapp_markup(user_id)
        )
    else:
        user_states[user_id] = "AWAITING_PASSWORD"
        bot.edit_message_text(
            "✅ <b>Channel Verification Complete!</b>\n\n"
            "🔐 এখন আপনার <b>VIP Access Password</b> টি চ্যাটে লিখুন:",
            call.message.chat.id,
            call.message.message_id
        )

# ═══════════════════════════════════════════════════════════
# ADMIN CONTROL PANEL (/admin)
# ═══════════════════════════════════════════════════════════
def get_admin_markup():
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("🔑 Generate Password", callback_data="adm_gen_pass"),
        types.InlineKeyboardButton("📋 Active Passwords", callback_data="adm_list_pass")
    )
    kb.add(
        types.InlineKeyboardButton("👥 VIP Users List", callback_data="adm_list_users"),
        types.InlineKeyboardButton("📊 Bot Stats", callback_data="adm_stats")
    )
    return kb

@bot.message_handler(commands=["admin"])
def handle_admin(message):
    if message.from_user.id != ADMIN_ID:
        return
    user_states.pop(ADMIN_ID, None)
    bot.send_message(
        ADMIN_ID,
        "👑 <b>AURIX VIP ADMIN CONTROL PANEL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "নিচের বাটনগুলো থেকে পাসওয়ার্ড তৈরি, মেয়াদ নির্ধারণ এবং ইউজার ম্যানেজ করুন:",
        reply_markup=get_admin_markup()
    )

@bot.callback_query_handler(func=lambda call: call.data.startswith("adm_"))
def handle_admin_callbacks(call):
    if call.from_user.id != ADMIN_ID:
        bot.answer_callback_query(call.id, "Unauthorized!", show_alert=True)
        return

    data = call.data

    if data == "adm_back":
        user_states.pop(ADMIN_ID, None)
        bot.edit_message_text(
            "👑 <b>AURIX VIP ADMIN CONTROL PANEL</b>\n━━━━━━━━━━━━━━━━━━━━",
            ADMIN_ID, call.message.message_id, reply_markup=get_admin_markup()
        )

    elif data == "adm_gen_pass":
        kb = types.InlineKeyboardMarkup(row_width=2)
        kb.add(
            types.InlineKeyboardButton("⏱ 1 Hour", callback_data="adm_make_1h"),
            types.InlineKeyboardButton("📅 1 Day", callback_data="adm_make_1d"),
            types.InlineKeyboardButton("📅 3 Days", callback_data="adm_make_3d"),
            types.InlineKeyboardButton("📅 7 Days", callback_data="adm_make_7d"),
            types.InlineKeyboardButton("📅 30 Days", callback_data="adm_make_30d"),
            types.InlineKeyboardButton("♾ Lifetime", callback_data="adm_make_life")
        )
        kb.add(types.InlineKeyboardButton("✍️ Custom Days / Hours", callback_data="adm_make_custom"))
        kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="adm_back"))
        bot.edit_message_text(
            "🔑 <b>Select Password Validity Duration:</b>\n"
            "কত সময় বা কত দিনের জন্য পাসওয়ার্ড বানাতে চান তা সিলেক্ট করুন:",
            ADMIN_ID, call.message.message_id, reply_markup=kb
        )

    elif data.startswith("adm_make_"):
        mode = data.replace("adm_make_", "")
        if mode == "custom":
            user_states[ADMIN_ID] = "ADMIN_CUSTOM_DURATION"
            bot.edit_message_text(
                "✍️ <b>Custom Duration লিখুন:</b>\n\n"
                "উদাহরণ:\n"
                "• <code>12h</code> (১২ ঘণ্টার জন্য)\n"
                "• <code>5d</code> (৫ দিনের জন্য)\n"
                "• <code>2026-12-31 23:59</code> (নির্দিষ্ট তারিখ ও সময় পর্যন্ত)",
                ADMIN_ID, call.message.message_id
            )
            return

        now = int(time.time())
        durations = {
            "1h": now + 3600,
            "1d": now + 86400,
            "3d": now + 86400 * 3,
            "7d": now + 86400 * 7,
            "30d": now + 86400 * 30,
            "life": None
        }
        exp_ts = durations.get(mode)
        new_pass = generate_aurix_password()

        conn = get_db()
        conn.execute(
            "INSERT INTO passwords (code, expires_at, created_at) VALUES (?, ?, ?)",
            (new_pass, exp_ts, now)
        )
        conn.commit()
        conn.close()

        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("➕ Generate Another", callback_data="adm_gen_pass"))
        kb.add(types.InlineKeyboardButton("🔙 Admin Menu", callback_data="adm_back"))

        bot.edit_message_text(
            f"✅ <b>NEW PASSWORD GENERATED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🔑 <b>Password:</b> <code>{new_pass}</code>\n"
            f"⏳ <b>Expires At:</b> <code>{format_expiry(exp_ts)}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"<i>কপি করতে পাসওয়ার্ডের ওপর ট্যাপ করুন।</i>",
            ADMIN_ID, call.message.message_id, reply_markup=kb
        )

    elif data == "adm_list_pass":
        conn = get_db()
        rows = conn.execute("SELECT * FROM passwords ORDER BY created_at DESC LIMIT 20").fetchall()
        conn.close()

        now = int(time.time())
        text = "📋 <b>GENERATED PASSWORDS (LATEST 20):</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        if not rows:
            text += "কোনো জেনারেট করা পাসওয়ার্ড নেই।\n"
        else:
            for r in rows:
                status = "✅ Active" if (r["expires_at"] is None or r["expires_at"] > now) else "❌ Expired"
                text += f"• <code>{r['code']}</code> | {status}\n  ⏳ {format_expiry(r['expires_at'])} (Used: {r['used_count']})\n"

        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🗑 Clear Expired Passwords", callback_data="adm_clear_exp"))
        kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="adm_back"))
        bot.edit_message_text(text, ADMIN_ID, call.message.message_id, reply_markup=kb)

    elif data == "adm_clear_exp":
        now = int(time.time())
        conn = get_db()
        conn.execute("DELETE FROM passwords WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,))
        conn.commit()
        conn.close()
        bot.answer_callback_query(call.id, "🗑 Expired passwords deleted!")
        handle_admin_callbacks(type("obj", (object,), {"from_user": call.from_user, "data": "adm_list_pass", "message": call.message, "id": call.id}))

    elif data == "adm_list_users":
        conn = get_db()
        users = conn.execute("SELECT * FROM users ORDER BY first_seen DESC LIMIT 15").fetchall()
        conn.close()

        text = "👥 <b>RECENT USERS (LATEST 15):</b>\n━━━━━━━━━━━━━━━━━━━━\n"
        for u in users:
            st = "🟢 VIP" if is_user_access_valid(u) else "🔴 Unverified/Expired"
            text += (
                f"• <b>{u['full_name']}</b> (<code>{u['user_id']}</code>)\n"
                f"  Status: {st} | Pass: <code>{u['used_password'] or 'None'}</code>\n"
                f"  IP: <code>{u['ip_address']}</code> | Dev: <code>{u['device_id']}</code>\n"
            )
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="adm_back"))
        bot.edit_message_text(text, ADMIN_ID, call.message.message_id, reply_markup=kb)

    elif data == "adm_stats":
        conn = get_db()
        tot_u = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        ver_u = conn.execute("SELECT COUNT(*) FROM users WHERE verified = 1").fetchone()[0]
        tot_p = conn.execute("SELECT COUNT(*) FROM passwords").fetchone()[0]
        conn.close()

        text = (
            f"📊 <b>SYSTEM STATISTICS</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 Total Users: <b>{tot_u}</b>\n"
            f"✅ Active VIP Users: <b>{ver_u}</b>\n"
            f"🔑 Generated Passwords: <b>{tot_p}</b>\n"
            f"🔐 Master Password: <code>{MASTER_PASSWORD}</code>"
        )
        kb = types.InlineKeyboardMarkup()
        kb.add(types.InlineKeyboardButton("🔙 Back", callback_data="adm_back"))
        bot.edit_message_text(text, ADMIN_ID, call.message.message_id, reply_markup=kb)

# ═══════════════════════════════════════════════════════════
# TEXT MESSAGE HANDLER
# ═══════════════════════════════════════════════════════════
@bot.message_handler(func=lambda m: True, content_types=["text"])
def handle_text_messages(message):
    user_id = message.from_user.id
    text = message.text.strip()
    state = user_states.get(user_id)

    if user_id == ADMIN_ID and state == "ADMIN_CUSTOM_DURATION":
        now = int(time.time())
        exp_ts = None
        try:
            if re.match(r"^\d+h$", text.lower()):
                hours = int(text.lower().replace("h", ""))
                exp_ts = now + hours * 3600
            elif re.match(r"^\d+d$", text.lower()):
                days = int(text.lower().replace("d", ""))
                exp_ts = now + days * 86400
            else:
                dt = datetime.strptime(text, "%Y-%m-%d %H:%M")
                exp_ts = int(dt.timestamp())
        except Exception:
            bot.send_message(ADMIN_ID, "❌ ভুল ফরম্যাট! উদাহরণ: <code>12h</code> অথবা <code>5d</code> অথবা <code>2026-12-31 23:59</code> লিখুন।")
            return

        new_pass = generate_aurix_password()
        conn = get_db()
        conn.execute("INSERT INTO passwords (code, expires_at, created_at) VALUES (?, ?, ?)", (new_pass, exp_ts, now))
        conn.commit()
        conn.close()
        user_states.pop(ADMIN_ID, None)

        bot.send_message(
            ADMIN_ID,
            f"✅ <b>CUSTOM PASSWORD CREATED!</b>\n"
            f"🔑 <b>Password:</b> <code>{new_pass}</code>\n"
            f"⏳ <b>Expires At:</b> <code>{format_expiry(exp_ts)}</code>",
            reply_markup=get_admin_markup()
        )
        return

    if state == "AWAITING_PASSWORD":
        not_joined = check_channels_joined(user_id)
        if not_joined:
            bot.send_message(user_id, "❌ আগে সব চ্যানেলে জয়েন করুন!", reply_markup=get_join_markup())
            return

        now = int(time.time())
        valid_pass = False
        expires_at = None

        if text == MASTER_PASSWORD:
            valid_pass = True
            expires_at = None
        else:
            conn = get_db()
            p_row = conn.execute("SELECT * FROM passwords WHERE code = ?", (text,)).fetchone()
            if p_row:
                if p_row["expires_at"] is None or p_row["expires_at"] > now:
                    valid_pass = True
                    expires_at = p_row["expires_at"]
                    conn.execute("UPDATE passwords SET used_count = used_count + 1 WHERE code = ?", (text,))
                    conn.commit()
                else:
                    conn.close()
                    bot.send_message(user_id, "⏳ <b>এই পাসওয়ার্ডটির মেয়াদ শেষ (Expired) হয়ে গেছে!</b>\nঅ্যাডমিনের কাছ থেকে নতুন পাসওয়ার্ড নিন।")
                    return
            conn.close()

        if valid_pass:
            user_states.pop(user_id, None)
            conn = get_db()
            conn.execute(
                "UPDATE users SET verified = 1, used_password = ?, expires_at = ? WHERE user_id = ?",
                (text, expires_at, user_id)
            )
            conn.commit()
            conn.close()

            bot.send_message(
                user_id,
                f"🎉 <b>Password Accepted! Access Unlocked.</b>\n"
                f"⏳ <b>Validity:</b> <code>{format_expiry(expires_at)}</code>\n\n"
                f"নিচের বাটনে ক্লিক করে সরাসরি VIP প্যানেলে প্রবেশ করুন (ভেতরে আর কোনো পাসওয়ার্ড লাগবে না):",
                reply_markup=get_webapp_markup(user_id)
            )
        else:
            bot.send_message(user_id, "❌ <b>ভুল পাসওয়ার্ড!</b> সঠিক VIP পাসওয়ার্ড দিন অথবা /start চাপুন।")

# ═══════════════════════════════════════════════════════════
# FLASK WEB SERVER
# ═══════════════════════════════════════════════════════════
@app.route("/")
@app.route("/health")
def home():
    return "OK", 200

@app.route("/app")
def serve_webapp():
    uid = request.args.get("uid", "").strip()
    if not uid.isdigit():
        return "<h2 style='color:red;text-align:center;margin-top:50px;'>Unauthorized Access! Open from Telegram Bot.</h2>", 403

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE user_id = ?", (int(uid),)).fetchone()
    conn.close()

    if not is_user_access_valid(user):
        return "<h2 style='color:red;text-align:center;margin-top:50px;'>Access Expired or Not Verified! Go to Bot & send /start</h2>", 403

    return send_file("index.html")

@app.route("/api/track", methods=["POST"])
def track_device():
    data = request.get_json(silent=True) or {}
    uid = str(data.get("uid", "")).strip()
    device_id = str(data.get("device_id", "Unknown"))[:64]
    user_agent = request.headers.get("User-Agent", "Unknown")

    forwarded = request.headers.get("X-Forwarded-For", "")
    ip_addr = forwarded.split(",")[0].strip() if forwarded else (request.remote_addr or "Unknown")

    if not uid.isdigit():
        return jsonify({"ok": False}), 400

    user_id = int(uid)
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
    if not user or not is_user_access_valid(user):
        conn.close()
        return jsonify({"ok": False, "expired": True}), 403

    need_alert = (user["alert_sent"] == 0) or (user["device_id"] != device_id and user["device_id"] != "Pending")

    conn.execute(
        "UPDATE users SET ip_address = ?, device_id = ?, user_agent = ?, alert_sent = 1 WHERE user_id = ?",
        (ip_addr, device_id, user_agent, user_id)
    )
    conn.commit()
    conn.close()

    if need_alert:
        threading.Thread(
            target=send_admin_new_user_alert,
            args=(user_id, user["full_name"], user["username"], ip_addr, device_id, user_agent, user["used_password"] or MASTER_PASSWORD),
            daemon=True
        ).start()

    return jsonify({"ok": True})

def run_bot():
    lock_file = open("/tmp/aurix_bot_polling.lock", "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    bot.remove_webhook()
    bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)

threading.Thread(target=run_bot, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)