import os
import re
import time
import fcntl
import sqlite3
import secrets
import string
import threading
from datetime import datetime
import requests
import telebot
from telebot import types
from flask import Flask, request, jsonify, send_file

# ═══════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════
BOT_TOKEN = os.environ.get("BOT_TOKEN", "9089192142:AAFKcAX0sazolrOVKmgP_x-eckNd7hUWeko").strip()
SUPER_ADMIN_ID = int(os.environ.get("ADMIN_ID", "7586962564"))
MASTER_PASSWORD = os.environ.get("MASTER_PASSWORD", "17779544978").strip()

SUPPORT_USERNAME = "@CANDLE_HUNTER_01"
DEVELOPER_USERNAME = "@tamim_bhai_dv"

CHANNELS = [
    {"username": "@unknownapps1", "url": "https://t.me/unknownapps1", "name": "Unknown Apps 1"},
    {"username": "@neo_x_club_officiall", "url": "https://t.me/neo_x_club_officiall", "name": "Neo X Club Official"}
]

DEFAULT_WEBAPP_URL = (
    os.environ.get("WEBAPP_BASE_URL")
    or os.environ.get("RENDER_EXTERNAL_URL")
    or "https://your-service-name.onrender.com"
).rstrip("/")

PORT = int(os.environ.get("PORT", 10000))
DB_PATH = os.environ.get("DB_PATH", "aurix_bot.db")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True)
app = Flask(__name__)

# ═══════════════════════════════════════════════════════════
# DATABASE SETUP (SQLite)
# ═══════════════════════════════════════════════════════════
DB_LOCK = threading.Lock()

def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with DB_LOCK:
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
        c.execute("""
            CREATE TABLE IF NOT EXISTS admins (
                user_id INTEGER PRIMARY KEY,
                added_by INTEGER,
                added_at INTEGER
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        c.execute(
            "INSERT OR IGNORE INTO admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
            (SUPER_ADMIN_ID, SUPER_ADMIN_ID, int(time.time()))
        )
        c.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            ("webapp_url", DEFAULT_WEBAPP_URL)
        )
        conn.commit()
        conn.close()

init_db()

# ═══════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════
user_states = {}

def get_webapp_base_url():
    with DB_LOCK:
        conn = get_db()
        row = conn.execute("SELECT value FROM settings WHERE key = 'webapp_url'").fetchone()
        conn.close()
    url = (row["value"] if row and row["value"] else DEFAULT_WEBAPP_URL).strip().rstrip("/")
    if not url.startswith("http"):
        url = DEFAULT_WEBAPP_URL
    return url

def set_webapp_base_url(new_url):
    clean = new_url.strip().rstrip("/")
    if not (clean.startswith("https://") or clean.startswith("http://")):
        return False
    with DB_LOCK:
        conn = get_db()
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('webapp_url', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (clean,)
        )
        conn.commit()
        conn.close()
    return True

def is_admin(user_id):
    if int(user_id) == int(SUPER_ADMIN_ID):
        return True
    with DB_LOCK:
        conn = get_db()
        row = conn.execute("SELECT 1 FROM admins WHERE user_id = ?", (int(user_id),)).fetchone()
        conn.close()
    return row is not None

def add_admin_user(new_admin_id, added_by):
    with DB_LOCK:
        conn = get_db()
        conn.execute(
            "INSERT OR IGNORE INTO admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
            (int(new_admin_id), int(added_by), int(time.time()))
        )
        conn.commit()
        conn.close()

def ensure_user_record(tg_user):
    user_id = tg_user.id
    full_name = f"{tg_user.first_name or ''} {tg_user.last_name or ''}".strip() or "User"
    username = tg_user.username or ""
    now = int(time.time())
    with DB_LOCK:
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if not user:
            conn.execute(
                "INSERT INTO users (user_id, full_name, username, first_seen) VALUES (?, ?, ?, ?)",
                (user_id, full_name, username, now)
            )
            conn.commit()
            user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        else:
            conn.execute(
                "UPDATE users SET full_name = ?, username = ? WHERE user_id = ?",
                (full_name, username, user_id)
            )
            conn.commit()
            user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        conn.close()
    return user

def generate_aurix_password():
    chars = string.ascii_lowercase + string.digits
    rand_part = "".join(secrets.choice(chars) for _ in range(8))
    return f"aurix-{rand_part}"

def format_expiry(ts):
    if ts is None:
        return "লাইফটাইম (সীমাহীন)"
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
    if not user_row:
        return False
    if is_admin(user_row["user_id"]):
        return True
    if user_row["verified"] != 1 or user_row["is_banned"] == 1:
        return False
    exp = user_row["expires_at"]
    if exp is not None and int(time.time()) > exp:
        with DB_LOCK:
            conn = get_db()
            conn.execute("UPDATE users SET verified = 0 WHERE user_id = ?", (user_row["user_id"],))
            conn.commit()
            conn.close()
        return False
    return True

# ═══════════════════════════════════════════════════════════
# KEYBOARDS (ALL KEYBOARD BUTTONS IN ENGLISH)
# ═══════════════════════════════════════════════════════════
def get_main_keyboard(user_id):
    kb = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    kb.add(
        types.KeyboardButton("📊 Statistics"),
        types.KeyboardButton("📡 Signal")
    )
    kb.add(
        types.KeyboardButton("🛠 Support"),
        types.KeyboardButton("👨‍💻 Developer")
    )
    if is_admin(user_id):
        kb.add(
            types.KeyboardButton("🔑 Generate Key"),
            types.KeyboardButton("➕ Add Admin")
        )
        kb.add(
            types.KeyboardButton("📋 Passwords"),
            types.KeyboardButton("👥 Users")
        )
        kb.add(
            types.KeyboardButton("🌐 Set WebApp URL")
        )
    return kb

def get_join_markup():
    markup = types.InlineKeyboardMarkup(row_width=1)
    for ch in CHANNELS:
        markup.add(types.InlineKeyboardButton(f"📢 Join {ch['name']}", url=ch["url"]))
    markup.add(types.InlineKeyboardButton("✅ Joined! Verify Now", callback_data="check_join"))
    return markup

def get_webapp_markup(user_id):
    markup = types.InlineKeyboardMarkup()
    webapp_url = f"{get_webapp_base_url()}/app?uid={user_id}"
    web_info = types.WebAppInfo(url=webapp_url)
    markup.add(types.InlineKeyboardButton("🚀 Open VIP Signal Panel", web_app=web_info))
    return markup

def send_admin_new_user_alert(user_id, full_name, username, ip_addr, device_id, user_agent, used_pass):
    caption = (
        f"🚨 <b>নতুন ভিআইপি ইউজার কানেক্ট হয়েছে!</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>নাম:</b> {full_name}\n"
        f"🔗 <b>ইউজারনেম:</b> @{username if username else 'নেই'}\n"
        f"🆔 <b>ইউজার আইডি:</b> <code>{user_id}</code>\n"
        f"🔑 <b>ব্যবহৃত পাসওয়ার্ড:</b> <code>{used_pass}</code>\n"
        f"🌐 <b>আইপি ঠিকানা:</b> <code>{ip_addr}</code>\n"
        f"📱 <b>ডিভাইস আইডি:</b> <code>{device_id}</code>\n"
        f"🖥 <b>ডিভাইস তথ্য:</b> <code>{user_agent[:120]}</code>\n"
        f"⏰ <b>সময়:</b> {datetime.now().strftime('%Y-%m-%d %I:%M:%S %p')}\n"
        f"━━━━━━━━━━━━━━━━━━━━"
    )
    try:
        photos = bot.get_user_profile_photos(user_id, limit=1)
        if photos.total_count > 0:
            file_id = photos.photos[0][-1].file_id
            bot.send_photo(SUPER_ADMIN_ID, file_id, caption=caption)
            return
    except Exception:
        pass
    try:
        bot.send_message(SUPER_ADMIN_ID, caption)
    except Exception:
        pass

# ═══════════════════════════════════════════════════════════
# RESPONSE HELPERS FOR COMMON ACTIONS
# ═══════════════════════════════════════════════════════════
def send_statistics_bangla(chat_id, user_id):
    with DB_LOCK:
        conn = get_db()
        tot_u = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        ver_u = conn.execute("SELECT COUNT(*) FROM users WHERE verified = 1").fetchone()[0]
        tot_p = conn.execute("SELECT COUNT(*) FROM passwords").fetchone()[0]
        tot_a = conn.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
        conn.close()

    text = (
        f"📊 <b>বট স্ট্যাটাস ও পরিসংখ্যান</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>মোট সদস্য / ইউজার:</b> <code>{tot_u}</code> জন\n"
        f"✅ <b>ভেরিফায়েড ভিআইপি ইউজার:</b> <code>{ver_u}</code> জন\n"
        f"🔑 <b>তৈরিকৃত পাসওয়ার্ড:</b> <code>{tot_p}</code> টি\n"
    )
    if is_admin(user_id):
        text += f"🛡 <b>মোট অ্যাডমিন:</b> <code>{tot_a}</code> জন\n"
    text += "━━━━━━━━━━━━━━━━━━━━"
    bot.send_message(chat_id, text, reply_markup=get_main_keyboard(user_id))

def send_support_bangla(chat_id, user_id):
    text = (
        f"🛠 <b>সাপোর্ট সেন্টার</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"কোনো সমস্যা হলে সাপোর্টে জানাবেন ধন্যবাদ।\n\n"
        f"📩 <b>সাপোর্ট আইডি:</b> {SUPPORT_USERNAME}"
    )
    bot.send_message(chat_id, text, reply_markup=get_main_keyboard(user_id))

def send_developer_bangla(chat_id, user_id):
    text = (
        f"👨‍💻 <b>ডেভেলপার তথ্য</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"এরকম ধরনের ওয়েব, বট বা এপিকে বানাতে চাইলে ডেভেলপারের সাথে যোগাযোগ করুন।\n\n"
        f"💻 <b>ডেভেলপার আইডি:</b> {DEVELOPER_USERNAME}"
    )
    bot.send_message(chat_id, text, reply_markup=get_main_keyboard(user_id))

def send_signal_panel_bangla(message):
    user_id = message.from_user.id
    user = ensure_user_record(message.from_user)

    if user["is_banned"] == 1 and not is_admin(user_id):
        bot.send_message(user_id, "🚫 আপনার অ্যাকাউন্টটি ব্লক করা হয়েছে।", reply_markup=get_main_keyboard(user_id))
        return

    not_joined = check_channels_joined(user_id)
    if not_joined and not is_admin(user_id):
        bot.send_message(
            user_id,
            "🔒 সিগনাল প্যানেল ব্যবহার করতে হলে আগে নিচের সব চ্যানেলে জয়েন করুন এবং ভেরিফাই করুন:",
            reply_markup=get_join_markup()
        )
        return

    if is_user_access_valid(user):
        exp_text = "অ্যাডমিন অ্যাক্সেস" if is_admin(user_id) else format_expiry(user["expires_at"])
        bot.send_message(
            user_id,
            f"📡 <b>সিগনাল ওয়েব প্যানেল প্রস্তুত!</b>\n"
            f"⏳ <b>মেয়াদ:</b> <code>{exp_text}</code>\n\n"
            f"নিচের বাটনে চাপ দিয়ে টেলিগ্রাম ওয়েব প্যানেল ওপেন করুন:",
            reply_markup=get_webapp_markup(user_id)
        )
    else:
        user_states[user_id] = "AWAITING_PASSWORD"
        bot.send_message(
            user_id,
            "🔐 সিগনাল প্যানেল চালু করতে আপনার <b>ভিআইপি পাসওয়ার্ড</b> টি লিখুন:",
            reply_markup=get_main_keyboard(user_id)
        )

def open_admin_key_menu(chat_id):
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("1 Hour", callback_data="adm_make_1h"),
        types.InlineKeyboardButton("1 Day", callback_data="adm_make_1d"),
        types.InlineKeyboardButton("3 Days", callback_data="adm_make_3d"),
        types.InlineKeyboardButton("7 Days", callback_data="adm_make_7d"),
        types.InlineKeyboardButton("30 Days", callback_data="adm_make_30d"),
        types.InlineKeyboardButton("Lifetime", callback_data="adm_make_life")
    )
    kb.add(types.InlineKeyboardButton("Custom Duration", callback_data="adm_make_custom"))
    bot.send_message(
        chat_id,
        "🔑 <b>পাসওয়ার্ডের মেয়াদ নির্বাচন করুন:</b>\nকত সময় বা কত দিনের জন্য নতুন পাসওয়ার্ড বানাতে চান তা বেছে নিন:",
        reply_markup=kb
    )

# ═══════════════════════════════════════════════════════════
# TELEGRAM BOT HANDLERS
# ═══════════════════════════════════════════════════════════
@bot.message_handler(commands=["start"])
def handle_start(message):
    user_id = message.from_user.id
    user = ensure_user_record(message.from_user)

    if user["is_banned"] == 1 and not is_admin(user_id):
        bot.send_message(user_id, "🚫 আপনার অ্যাক্সেস সীমিত করা হয়েছে।", reply_markup=get_main_keyboard(user_id))
        return

    not_joined = check_channels_joined(user_id)
    if not_joined and not is_admin(user_id):
        user_states.pop(user_id, None)
        bot.send_message(
            user_id,
            f"👋 স্বাগতম <b>{user['full_name']}</b>!\n\n"
            f"🔒 বট ও সিগনাল প্যানেল ব্যবহার করতে হলে প্রথমে নিচের চ্যানেলগুলোতে জয়েন করুন।\n"
            f"জয়েন করার পর <b>Joined! Verify Now</b> বাটনে চাপ দিন:",
            reply_markup=get_join_markup()
        )
        return

    if is_user_access_valid(user):
        user_states.pop(user_id, None)
        exp_text = "অ্যাডমিন অ্যাক্সেস" if is_admin(user_id) else format_expiry(user["expires_at"])
        bot.send_message(
            user_id,
            f"✅ <b>আপনার অ্যাক্সেস সক্রিয় রয়েছে!</b>\n"
            f"⏳ <b>মেয়াদ:</b> <code>{exp_text}</code>\n\n"
            f"নিচের কিবোর্ড বাটন অথবা ওয়েব প্যানেল বাটন ব্যবহার করুন:",
            reply_markup=get_main_keyboard(user_id)
        )
        bot.send_message(
            user_id,
            "📡 ওয়েব প্যানেল খুলতে নিচের বাটনে চাপ দিন:",
            reply_markup=get_webapp_markup(user_id)
        )
        return

    user_states[user_id] = "AWAITING_PASSWORD"
    bot.send_message(
        user_id,
        "✅ <b>চ্যানেল ভেরিফিকেশন সম্পন্ন হয়েছে!</b>\n\n"
        "🔐 এখন আপনার <b>ভিআইপি পাসওয়ার্ড</b> টি লিখে পাঠান:",
        reply_markup=get_main_keyboard(user_id)
    )

@bot.message_handler(commands=["admin"])
def handle_admin_cmd(message):
    user_id = message.from_user.id
    if not is_admin(user_id):
        bot.send_message(user_id, "❌ এই কমান্ডটি শুধুমাত্র অ্যাডমিনদের জন্য।", reply_markup=get_main_keyboard(user_id))
        return
    user_states.pop(user_id, None)
    bot.send_message(
        user_id,
        "🛡 <b>অ্যাডমিন প্যানেল সক্রিয় করা হয়েছে।</b>\nকিবোর্ডের অ্যাডমিন বাটনগুলো ব্যবহার করুন।",
        reply_markup=get_main_keyboard(user_id)
    )

@bot.callback_query_handler(func=lambda call: call.data == "check_join")
def callback_check_join(call):
    user_id = call.from_user.id
    ensure_user_record(call.from_user)
    not_joined = check_channels_joined(user_id)
    if not_joined and not is_admin(user_id):
        bot.answer_callback_query(call.id, "❌ আপনি এখনো সব চ্যানেলে জয়েন করেননি!", show_alert=True)
        return

    bot.answer_callback_query(call.id, "✅ চ্যানেল ভেরিফাই সফল হয়েছে!")
    with DB_LOCK:
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        conn.close()

    if is_user_access_valid(user):
        bot.edit_message_text(
            "✅ <b>অ্যাক্সেস সক্রিয় আছে!</b> নিচের বাটন থেকে ওয়েব প্যানেল ওপেন করুন:",
            call.message.chat.id,
            call.message.message_id,
            reply_markup=get_webapp_markup(user_id)
        )
    else:
        user_states[user_id] = "AWAITING_PASSWORD"
        bot.edit_message_text(
            "✅ <b>চ্যানেল ভেরিফিকেশন সম্পন্ন হয়েছে!</b>\n\n"
            "🔐 এখন আপনার <b>ভিআইপি পাসওয়ার্ড</b> টি চ্যাটে লিখুন:",
            call.message.chat.id,
            call.message.message_id
        )

@bot.callback_query_handler(func=lambda call: call.data.startswith("adm_"))
def handle_admin_callbacks(call):
    user_id = call.from_user.id
    if not is_admin(user_id):
        bot.answer_callback_query(call.id, "❌ অনুমতি নেই!", show_alert=True)
        return

    data = call.data

    if data == "adm_make_custom":
        user_states[user_id] = "ADMIN_CUSTOM_DURATION"
        bot.edit_message_text(
            "✍️ <b>কাস্টম মেয়াদ লিখুন:</b>\n\n"
            "উদাহরণ:\n"
            "• <code>12h</code> (১২ ঘণ্টার জন্য)\n"
            "• <code>5d</code> (৫ দিনের জন্য)\n"
            "• <code>2026-12-31 23:59</code> (নির্দিষ্ট তারিখ ও সময় পর্যন্ত)",
            call.message.chat.id,
            call.message.message_id
        )
        return

    if data.startswith("adm_make_"):
        mode = data.replace("adm_make_", "")
        now = int(time.time())
        durations = {
            "1h": now + 3600,
            "1d": now + 86400,
            "3d": now + 86400 * 3,
            "7d": now + 86400 * 7,
            "30d": now + 86400 * 30,
            "life": None
        }
        if mode not in durations:
            return
        exp_ts = durations[mode]
        new_pass = generate_aurix_password()

        with DB_LOCK:
            conn = get_db()
            conn.execute(
                "INSERT INTO passwords (code, expires_at, created_at) VALUES (?, ?, ?)",
                (new_pass, exp_ts, now)
            )
            conn.commit()
            conn.close()

        bot.answer_callback_query(call.id, "✅ নতুন পাসওয়ার্ড তৈরি হয়েছে!")
        bot.edit_message_text(
            f"✅ <b>নতুন পাসওয়ার্ড তৈরি হয়েছে!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🔑 <b>পাসওয়ার্ড:</b> <code>{new_pass}</code>\n"
            f"⏳ <b>মেয়াদ শেষ হবে:</b> <code>{format_expiry(exp_ts)}</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━",
            call.message.chat.id,
            call.message.message_id
        )

# ═══════════════════════════════════════════════════════════
# TEXT & KEYBOARD HANDLER
# ═══════════════════════════════════════════════════════════
@bot.message_handler(func=lambda m: True, content_types=["text"])
def handle_text_messages(message):
    user_id = message.from_user.id
    text = message.text.strip()
    ensure_user_record(message.from_user)
    state = user_states.get(user_id)

    # অ্যাডমিনের ইনপুট স্টেটগুলো
    if is_admin(user_id) and state == "ADMIN_ADD_ADMIN":
        user_states.pop(user_id, None)
        if not text.isdigit():
            bot.send_message(
                user_id,
                "❌ সঠিক সংখ্যার টেলিগ্রাম ইউজার আইডি লিখুন (যেমন: <code>123456789</code>)।",
                reply_markup=get_main_keyboard(user_id)
            )
            return
        new_adm_id = int(text)
        add_admin_user(new_adm_id, user_id)
        bot.send_message(
            user_id,
            f"✅ নতুন অ্যাডমিন যুক্ত করা হয়েছে!\n🆔 <b>অ্যাডমিন আইডি:</b> <code>{new_adm_id}</code>",
            reply_markup=get_main_keyboard(user_id)
        )
        try:
            bot.send_message(
                new_adm_id,
                "🎉 আপনাকে এই বটের <b>অ্যাডমিন</b> হিসেবে যুক্ত করা হয়েছে। এখন আপনার কিবোর্ডে অ্যাডমিন বাটনগুলো দেখতে পাবেন।",
                reply_markup=get_main_keyboard(new_adm_id)
            )
        except Exception:
            pass
        return

    if is_admin(user_id) and state == "ADMIN_CUSTOM_DURATION":
        now = int(time.time())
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
            bot.send_message(
                user_id,
                "❌ ভুল ফরম্যাট! উদাহরণ: <code>12h</code>, <code>5d</code> অথবা <code>2026-12-31 23:59</code> লিখুন।",
                reply_markup=get_main_keyboard(user_id)
            )
            return

        new_pass = generate_aurix_password()
        with DB_LOCK:
            conn = get_db()
            conn.execute("INSERT INTO passwords (code, expires_at, created_at) VALUES (?, ?, ?)", (new_pass, exp_ts, now))
            conn.commit()
            conn.close()
        user_states.pop(user_id, None)

        bot.send_message(
            user_id,
            f"✅ <b>কাস্টম পাসওয়ার্ড তৈরি হয়েছে!</b>\n"
            f"🔑 <b>পাসওয়ার্ড:</b> <code>{new_pass}</code>\n"
            f"⏳ <b>মেয়াদ শেষ হবে:</b> <code>{format_expiry(exp_ts)}</code>",
            reply_markup=get_main_keyboard(user_id)
        )
        return

    if is_admin(user_id) and state == "ADMIN_SET_WEBAPP":
        user_states.pop(user_id, None)
        if set_webapp_base_url(text):
            bot.send_message(
                user_id,
                f"✅ ওয়েব অ্যাপ ইউআরএল আপডেট হয়েছে:\n<code>{get_webapp_base_url()}</code>",
                reply_markup=get_main_keyboard(user_id)
            )
        else:
            bot.send_message(
                user_id,
                "❌ সঠিক <code>https://...</code> লিংক দিন।",
                reply_markup=get_main_keyboard(user_id)
            )
        return

    # কমন কিবোর্ড বাটনসমূহ (ইংরেজি বাটন, বাংলা উত্তর)
    if text == "📊 Statistics":
        send_statistics_bangla(user_id, user_id)
        return

    if text == "🛠 Support":
        send_support_bangla(user_id, user_id)
        return

    if text == "👨‍💻 Developer":
        send_developer_bangla(user_id, user_id)
        return

    if text == "📡 Signal":
        send_signal_panel_bangla(message)
        return

    # শুধুমাত্র অ্যাডমিনদের কিবোর্ড বাটনসমূহ
    if text in ["🔑 Generate Key", "➕ Add Admin", "📋 Passwords", "👥 Users", "🌐 Set WebApp URL"]:
        if not is_admin(user_id):
            bot.send_message(user_id, "❌ এই বাটনটি শুধুমাত্র অ্যাডমিনদের জন্য।", reply_markup=get_main_keyboard(user_id))
            return

        if text == "🔑 Generate Key":
            open_admin_key_menu(user_id)
        elif text == "➕ Add Admin":
            user_states[user_id] = "ADMIN_ADD_ADMIN"
            bot.send_message(
                user_id,
                "➕ নতুন যে ইউজারকে অ্যাডমিন বানাতে চান, তার <b>টেলিগ্রাম ইউজার আইডি (Numeric ID)</b> লিখুন:",
                reply_markup=get_main_keyboard(user_id)
            )
        elif text == "📋 Passwords":
            now = int(time.time())
            with DB_LOCK:
                conn = get_db()
                rows = conn.execute("SELECT * FROM passwords ORDER BY created_at DESC LIMIT 15").fetchall()
                conn.close()
            msg_txt = "📋 <b>তৈরিকৃত পাসওয়ার্ডসমূহ (সর্বশেষ ১৫টি):</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            if not rows:
                msg_txt += "কোনো পাসওয়ার্ড তৈরি করা হয়নি।"
            else:
                for r in rows:
                    st = "সক্রিয়" if (r["expires_at"] is None or r["expires_at"] > now) else "মেয়াদোত্তীর্ণ"
                    msg_txt += f"• <code>{r['code']}</code> ({st}) — মেয়াদ: <code>{format_expiry(r['expires_at'])}</code>\n"
            bot.send_message(user_id, msg_txt, reply_markup=get_main_keyboard(user_id))
        elif text == "👥 Users":
            with DB_LOCK:
                conn = get_db()
                users = conn.execute("SELECT * FROM users ORDER BY first_seen DESC LIMIT 15").fetchall()
                conn.close()
            msg_txt = "👥 <b>সাম্প্রতিক ইউজার তালিকা (সর্বশেষ ১৫ জন):</b>\n━━━━━━━━━━━━━━━━━━━━\n"
            if not users:
                msg_txt += "কোনো ইউজার পাওয়া যায়নি।"
            else:
                for u in users:
                    st = "ভেরিফায়েড" if is_user_access_valid(u) else "অভেরিফায়েড"
                    msg_txt += f"• <b>{u['full_name']}</b> (<code>{u['user_id']}</code>) — {st}\n  আইপি: <code>{u['ip_address']}</code>\n"
            bot.send_message(user_id, msg_txt, reply_markup=get_main_keyboard(user_id))
        elif text == "🌐 Set WebApp URL":
            user_states[user_id] = "ADMIN_SET_WEBAPP"
            bot.send_message(
                user_id,
                f"🌐 বর্তমান ওয়েব অ্যাপ ইউআরএল:\n<code>{get_webapp_base_url()}</code>\n\nনতুন <code>https://...</code> লিংকটি পাঠান:",
                reply_markup=get_main_keyboard(user_id)
            )
        return

    # পাসওয়ার্ড যাচাই
    if state == "AWAITING_PASSWORD":
        not_joined = check_channels_joined(user_id)
        if not_joined and not is_admin(user_id):
            bot.send_message(user_id, "❌ আগে সব চ্যানেলে জয়েন করুন!", reply_markup=get_join_markup())
            return

        now = int(time.time())
        valid_pass = False
        expires_at = None

        if text == MASTER_PASSWORD:
            valid_pass = True
            expires_at = None
        else:
            with DB_LOCK:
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
                        bot.send_message(
                            user_id,
                            "⏳ <b>এই পাসওয়ার্ডটির মেয়াদ শেষ হয়ে গেছে!</b>\nনতুন পাসওয়ার্ডের জন্য যোগাযোগ করুন।",
                            reply_markup=get_main_keyboard(user_id)
                        )
                        return
                conn.close()

        if valid_pass:
            user_states.pop(user_id, None)
            with DB_LOCK:
                conn = get_db()
                conn.execute(
                    "UPDATE users SET verified = 1, used_password = ?, expires_at = ? WHERE user_id = ?",
                    (text, expires_at, user_id)
                )
                conn.commit()
                conn.close()

            bot.send_message(
                user_id,
                f"🎉 <b>পাসওয়ার্ড সঠিক হয়েছে! সিগনাল প্যানেল আনলক করা হয়েছে।</b>\n"
                f"⏳ <b>মেয়াদ:</b> <code>{format_expiry(expires_at)}</code>",
                reply_markup=get_main_keyboard(user_id)
            )
            bot.send_message(
                user_id,
                "📡 ওয়েব প্যানেল খুলতে নিচের বাটনে চাপ দিন:",
                reply_markup=get_webapp_markup(user_id)
            )
        else:
            bot.send_message(
                user_id,
                "❌ <b>ভুল পাসওয়ার্ড!</b> সঠিক ভিআইপি পাসওয়ার্ড লিখুন অথবা /start দিন।",
                reply_markup=get_main_keyboard(user_id)
            )
    else:
        bot.send_message(
            user_id,
            "ℹ️ নিচের কিবোর্ড বাটনগুলো ব্যবহার করুন অথবা /start লিখুন।",
            reply_markup=get_main_keyboard(user_id)
        )

# ═══════════════════════════════════════════════════════════
# FLASK WEB SERVER & STABILITY LOOP
# ═══════════════════════════════════════════════════════════
@app.route("/")
@app.route("/health")
def home():
    return "OK", 200

@app.route("/app")
def serve_webapp():
    uid = request.args.get("uid", "").strip()
    if not uid.isdigit():
        return "<h2 style='color:red;text-align:center;margin-top:50px;'>অনুমতি নেই! টেলিগ্রাম বট থেকে ওপেন করুন।</h2>", 403

    user_id = int(uid)
    with DB_LOCK:
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        conn.close()

    if not is_user_access_valid(user):
        return "<h2 style='color:red;text-align:center;margin-top:50px;'>অ্যাক্সেস মেয়াদোত্তীর্ণ বা ভেরিফায়েড নয়! বটে গিয়ে /start দিন।</h2>", 403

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
    with DB_LOCK:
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
            args=(
                user_id,
                user["full_name"],
                user["username"],
                ip_addr,
                device_id,
                user_agent,
                user["used_password"] or ("ADMIN" if is_admin(user_id) else MASTER_PASSWORD)
            ),
            daemon=True
        ).start()

    return jsonify({"ok": True})

def run_bot_resilient():
    lock_file = open("/tmp/aurix_bot_polling.lock", "w")
    try:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return

    try:
        bot.remove_webhook()
    except Exception:
        pass

    while True:
        try:
            bot.infinity_polling(
                timeout=30,
                long_polling_timeout=25,
                skip_pending=True,
                allowed_updates=["message", "callback_query"]
            )
        except Exception as e:
            print(f"[BOT POLLING RETRY] {e}")
            time.sleep(5)

def keep_alive_loop():
    time.sleep(15)
    while True:
        try:
            base = get_webapp_base_url()
            if base.startswith("https://") or base.startswith("http://"):
                requests.get(f"{base}/health", timeout=10)
        except Exception:
            pass
        time.sleep(240)

threading.Thread(target=run_bot_resilient, daemon=True).start()
threading.Thread(target=keep_alive_loop, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT)