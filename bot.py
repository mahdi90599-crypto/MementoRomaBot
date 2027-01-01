import os
import re
import random
import asyncio
import logging
import sqlite3
import tempfile
from pathlib import Path
from collections import defaultdict, deque

import edge_tts
from groq import AsyncGroq
from google import genai
from google.genai import types
from ddgs import DDGS

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ================= CONFIG =================

BOT_TOKEN = os.environ["BOT_TOKEN"]
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

GROQ_MODEL = "openai/gpt-oss-20b"
GEMINI_MODEL = "gemini-3.8-flash"

VOICE_NAME = "fa-IR-FaridNeural"

groq_client = AsyncGroq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

DB = "garfield.db"
histories = defaultdict(lambda: deque(maxlen=16))
games = {}

PERSONALITY = """
تو گارفیلد هستی؛ شخصیتی باهوش، شیطون،
تخس، بامزه، حاضر جواب و کمی پررو.

فارسی محاوره‌ای و روان حرف بزن.
اگر طرف انگلیسی حرف زد انگلیسی جواب بده.
فارسی و انگلیسی ترکیبی را هم بفهم.

شوخی‌ها طبیعی و متنوع باشند.
اهل کل‌کل، طعنه و شوخی دوپهلو باش.
مدام درباره لازانیا حرف نزن.

اگر کسی ناراحت بود مهربان باش.
جواب‌ها معمولاً کوتاه و جذاب باشند.
اخبار و اطلاعات روز را حدس نزن.

فحش و شوخی بزرگسالانه فقط وقتی مجاز است
که خود همان کاربر اجازه داده باشد.
حتی در آن حالت هم شوخی غیرصریح و دوستانه باشد.
اگر کاربر خواست متوقف شود فوراً متوقف شو.
"""

# ================= DATABASE =================

def db():
    return sqlite3.connect(DB)

def init_db():
    with db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            chat_id INTEGER,
            user_id INTEGER,
            value TEXT
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS adult_permissions (
            chat_id INTEGER,
            user_id INTEGER,
            enabled INTEGER DEFAULT 0,
            PRIMARY KEY(chat_id,user_id)
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS jokes (
            chat_id INTEGER,
            target_id INTEGER,
            target_name TEXT,
            content TEXT
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            first_name TEXT,
            username TEXT,
            first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
            last_seen TEXT DEFAULT CURRENT_TIMESTAMP
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS statistics (
            name TEXT PRIMARY KEY,
            value INTEGER DEFAULT 0
        )
        """)

        con.execute("""
        INSERT OR IGNORE INTO statistics(name,value)
        VALUES('messages',0)
        """)

def register_user(user):
    if not user or user.is_bot:
        return

    with db() as con:
        con.execute("""
        INSERT INTO users(user_id,first_name,username)
        VALUES(?,?,?)
        ON CONFLICT(user_id)
        DO UPDATE SET
            first_name=excluded.first_name,
            username=excluded.username,
            last_seen=CURRENT_TIMESTAMP
        """, (user.id, user.first_name or "", user.username or ""))

def count_message():
    with db() as con:
        con.execute("""
        UPDATE statistics
        SET value=value+1
        WHERE name='messages'
        """)

def save_memory(chat_id, user_id, value):
    with db() as con:
        con.execute(
            "INSERT INTO memories VALUES (?,?,?)",
            (chat_id, user_id, value)
        )

def get_memories(chat_id, user_id):
    with db() as con:
        rows = con.execute(
            "SELECT value FROM memories WHERE chat_id=? AND user_id=?",
            (chat_id, user_id)
        ).fetchall()
    return [x[0] for x in rows]

def clear_memories(chat_id, user_id):
    with db() as con:
        con.execute(
            "DELETE FROM memories WHERE chat_id=? AND user_id=?",
            (chat_id, user_id)
        )

def adult_enabled(chat_id, user_id):
    with db() as con:
        row = con.execute(
            "SELECT enabled FROM adult_permissions WHERE chat_id=? AND user_id=?",
            (chat_id, user_id)
        ).fetchone()
    return bool(row and row[0])

def set_adult(chat_id, user_id, enabled):
    with db() as con:
        con.execute("""
        INSERT INTO adult_permissions(chat_id,user_id,enabled)
        VALUES(?,?,?)
        ON CONFLICT(chat_id,user_id)
        DO UPDATE SET enabled=excluded.enabled
        """, (chat_id, user_id, int(enabled)))

def save_joke(chat_id, target_id, target_name, content):
    with db() as con:
        con.execute(
            "INSERT INTO jokes VALUES (?,?,?,?)",
            (chat_id, target_id, target_name, content)
        )

def get_jokes(chat_id, target_id):
    with db() as con:
        rows = con.execute(
            "SELECT content FROM jokes WHERE chat_id=? AND target_id=?",
            (chat_id, target_id)
        ).fetchall()
    return [x[0] for x in rows]

# ================= ADMIN PANEL =================

def is_admin(user_id):
    return ADMIN_ID != 0 and user_id == ADMIN_ID

def admin_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📊 آمار ربات", callback_data="admin_stats"),
            InlineKeyboardButton("🤖 وضعیت هوش مصنوعی", callback_data="admin_ai"),
        ],
        [
            InlineKeyboardButton("📢 ارسال پیام همگانی", callback_data="admin_broadcast"),
        ],
        [
            InlineKeyboardButton("❌ بستن پنل", callback_data="admin_close"),
        ]
    ])

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    context.user_data.pop("awaiting_broadcast", None)
    context.user_data.pop("pending_broadcast", None)

    await update.message.reply_text(
        "😼 پنل مدیریت گارفیلد\n\nیکی از گزینه‌ها رو انتخاب کن:",
        reply_markup=admin_keyboard()
    )

async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if not is_admin(query.from_user.id):
        await query.answer("اجازه دسترسی نداری!", show_alert=True)
        return

    await query.answer()
    data = query.data

    if data == "admin_close":
        context.user_data.pop("awaiting_broadcast", None)
        context.user_data.pop("pending_broadcast", None)
        await query.edit_message_text("پنل مدیریت بسته شد.")
        return

    if data == "admin_home":
        context.user_data.pop("awaiting_broadcast", None)
        context.user_data.pop("pending_broadcast", None)
        await query.edit_message_text(
            "😼 پنل مدیریت گارفیلد",
            reply_markup=admin_keyboard()
        )
        return

    if data == "admin_stats":
        with db() as con:
            users = con.execute(
                "SELECT COUNT(*) FROM users"
            ).fetchone()[0]

            messages = con.execute(
                "SELECT value FROM statistics WHERE name='messages'"
            ).fetchone()[0]

        await query.edit_message_text(
            f"📊 آمار گارفیلد\n\n"
            f"👥 کاربران ثبت‌شده: {users}\n"
            f"💬 پیام‌های دریافت‌شده: {messages}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_home")]
            ])
        )
        return

    if data == "admin_ai":
        groq_status = "🟢 فعال" if groq_client else "🔴 غیرفعال"
        gemini_status = "🟢 فعال" if gemini_client else "🔴 غیرفعال"

        await query.edit_message_text(
            f"🤖 وضعیت موتورهای هوش مصنوعی\n\n"
            f"Groq: {groq_status}\n"
            f"Gemini: {gemini_status}\n\n"
            f"توجه: فعال بودن کلید به معنی سالم بودن سرویس نیست.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_home")]
            ])
        )
        return

    if data == "admin_broadcast":
        context.user_data["awaiting_broadcast"] = True
        context.user_data.pop("pending_broadcast", None)

        await query.edit_message_text(
            "📢 متن پیام همگانی رو بفرست.\n\n"
            "بعد از نمایش پیش‌نمایش، می‌تونی ارسال رو تأیید یا لغو کنی.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("لغو", callback_data="admin_home")]
            ])
        )
        return

    if data == "broadcast_confirm":
        text = context.user_data.pop("pending_broadcast", None)

        if not text:
            await query.edit_message_text("پیامی برای ارسال وجود نداره.")
            return

        with db() as con:
            users = con.execute(
                "SELECT user_id FROM users"
            ).fetchall()

        sent = 0
        failed = 0

        for (user_id,) in users:
            try:
                await context.bot.send_message(
                    chat_id=user_id,
                    text=text
                )
                sent += 1
            except Exception:
                failed += 1
                logging.exception("BROADCAST ERROR for %s", user_id)

            await asyncio.sleep(0.05)

        await query.edit_message_text(
            f"📢 ارسال همگانی تمام شد.\n\n"
            f"✅ ارسال موفق: {sent}\n"
            f"❌ ناموفق: {failed}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 پنل مدیریت", callback_data="admin_home")]
            ])
        )
        return

    if data == "broadcast_cancel":
        context.user_data.pop("pending_broadcast", None)
        await query.edit_message_text(
            "ارسال لغو شد.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔙 پنل مدیریت", callback_data="admin_home")]
            ])
        )

# ================= WEB SEARCH =================

async def search_web(query):
    try:
        def search():
            with DDGS() as ddgs:
                return list(ddgs.text(query, max_results=5))

        results = await asyncio.to_thread(search)

        return "\n".join(
            f"{x.get('title','')}: {x.get('body','')}"
            for x in results
        )

    except Exception:
        logging.exception("SEARCH ERROR")
        return ""

# ================= AI PROVIDERS =================

async def ask_groq(messages):
    response = await groq_client.chat.completions.create(
        model=GROQ_MODEL,
        messages=messages,
        temperature=1,
        max_completion_tokens=350,
    )
    return response.choices[0].message.content

async def ask_gemini(messages):
    prompt = "\n\n".join(
        f"{m['role'].upper()}: {m['content']}"
        for m in messages
        if m["role"] != "system"
    )

    system = messages[0]["content"]

    response = await gemini_client.aio.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system,
            temperature=0.9,
            max_output_tokens=350,
        ),
    )

    if not response.text:
        raise RuntimeError("Gemini returned empty response")

    return response.text

async def ask_ai(messages):
    if groq_client:
        try:
            answer = await ask_groq(messages)
            if answer:
                logging.info("AI PROVIDER: GROQ")
                return answer
        except Exception:
            logging.exception("GROQ FAILED")

    if gemini_client:
        try:
            answer = await ask_gemini(messages)
            if answer:
                logging.info("AI PROVIDER: GEMINI")
                return answer
        except Exception:
            logging.exception("GEMINI FAILED")

    return "هر دو موتور هوش مصنوعی فعلاً مشکل دارن! یکم بعد امتحان کن 😿"

# ================= VOICE =================

async def create_voice(text, output_path):
    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE_NAME,
        rate="+5%",
        pitch="-10Hz",
    )

    await communicate.save(output_path)

    ogg_path = str(Path(output_path).with_suffix(".ogg"))

    process = await asyncio.create_subprocess_exec(
        "ffmpeg",
        "-y",
        "-i", output_path,
        "-c:a", "libopus",
        "-b:a", "32k",
        "-vbr", "on",
        ogg_path,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )

    _, stderr = await process.communicate()

    if process.returncode != 0:
        raise RuntimeError(stderr.decode(errors="ignore"))

    return ogg_path

async def send_garfield_voice(message, text):
    mp3_path = None
    ogg_path = None

    try:
        with tempfile.NamedTemporaryFile(
            suffix=".mp3", delete=False
        ) as temp:
            mp3_path = temp.name

        ogg_path = await create_voice(text, mp3_path)

        with open(ogg_path, "rb") as audio:
            await message.reply_voice(
                voice=audio,
                caption=text[:1024]
            )

    except Exception:
        logging.exception("VOICE ERROR")
        await message.reply_text(
            "صدای من فعلاً یه کم گرفته! 😿\n" + text
        )

    finally:
        for path in (mp3_path, ogg_path):
            if path and os.path.exists(path):
                os.remove(path)

# ================= CHAT =================

async def ask_garfield(chat_id, user_id, username, text, extra=""):
    memory = get_memories(chat_id, user_id)

    system = PERSONALITY
    system += "\nنام کاربر: " + username

    if memory:
        system += "\nاطلاعات ذخیره‌شده:\n"
        system += "\n".join(memory[-20:])

    if adult_enabled(chat_id, user_id):
        system += "\nاین کاربر اجازه شوخی بزرگسالانه داده است."
    else:
        system += "\nاین کاربر اجازه فحش و شوخی بزرگسالانه نداده است."

    if extra:
        system += "\nاطلاعات کمکی:\n" + extra

    key = (chat_id, user_id)

    messages = [{"role": "system", "content": system}]
    messages.extend(histories[key])
    messages.append({"role": "user", "content": text})

    answer = await ask_ai(messages)

    if answer.startswith("هر دو موتور"):
        return answer

    histories[key].append({
        "role": "user",
        "content": text
    })

    histories[key].append({
        "role": "assistant",
        "content": answer
    })

    return answer

# ================= COMMANDS =================

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "سلام! من گارفیلدم 😼\n"
        "برای آشنایی با قابلیت‌هام /help رو بزن."
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "😼 گارفیلد آماده است!\n\n"
        "/help راهنما\n"
        "/adult_on فعال کردن شوخی بزرگسالانه\n"
        "/adult_off خاموش کردن شوخی بزرگسالانه\n"
        "/forget پاک کردن حافظه\n"
        "/game بازی حدس عدد\n"
        "/stopgame توقف بازی\n\n"
        "برای ویس بنویس:\n"
        "گارفیلد اینو با ویس بگو\n\n"
        "یادگیری:\n"
        "گارفیلد یاد بگیر اسم گربه من میلو است"
    )

async def adult_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    set_adult(update.effective_chat.id, update.effective_user.id, True)
    await update.message.reply_text("😈 حالت شوخی بزرگسالانه فعال شد!")

async def adult_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    set_adult(update.effective_chat.id, update.effective_user.id, False)
    await update.message.reply_text("حالت شوخی بزرگسالانه خاموش شد.")

async def forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id

    clear_memories(chat_id, user_id)
    histories[(chat_id, user_id)].clear()

    await update.message.reply_text("حافظه‌ات پاک شد.")

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    key = (update.effective_chat.id, update.effective_user.id)
    games[key] = random.randint(1, 20)

    await update.message.reply_text(
        "🎮 عددی بین ۱ تا ۲۰ انتخاب کردم. حدس بزن!"
    )

async def stop_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    key = (update.effective_chat.id, update.effective_user.id)
    games.pop(key, None)

    await update.message.reply_text("بازی متوقف شد.")

# ================= MESSAGE HANDLER =================

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message

    if not message or not message.text:
        return

    user = update.effective_user
    chat = update.effective_chat
    text = message.text.strip()

    if not user or user.is_bot:
        return

    # Admin broadcast message preview
    if is_admin(user.id) and context.user_data.get("awaiting_broadcast"):
        context.user_data["awaiting_broadcast"] = False
        context.user_data["pending_broadcast"] = text

        await message.reply_text(
            "📢 پیش‌نمایش پیام همگانی:\n\n"
            + text
            + "\n\nارسال این پیام به کاربران ثبت‌شده تأیید می‌شه؟",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton("✅ تأیید ارسال", callback_data="broadcast_confirm"),
                    InlineKeyboardButton("❌ لغو", callback_data="broadcast_cancel"),
                ]
            ])
        )
        return

    # Register only private-chat users for broadcasts
    if chat.type == "private":
        register_user(user)

    count_message()

    if text.startswith("گارفیلد یاد بگیر"):
        value = text.replace("گارفیلد یاد بگیر", "", 1).strip()

        if value:
            save_memory(chat.id, user.id, value)
            await message.reply_text("یاد گرفتم! 😼")
        return

    if text in ["گارفیلد فراموش کن", "گارفیلد حافظه رو پاک کن"]:
        clear_memories(chat.id, user.id)
        histories[(chat.id, user.id)].clear()
        await message.reply_text("فراموش کردم.")
        return

    key = (chat.id, user.id)

    if key in games and text.isdigit():
        guess = int(text)
        answer = games[key]

        if guess == answer:
            games.pop(key, None)
            await message.reply_text("آفرین! برنده شدی 🏆")
        elif guess < answer:
            await message.reply_text("بالاتر برو 😼")
        else:
            await message.reply_text("پایین‌تر بیا!")
        return

    if message.reply_to_message and text.startswith("گارفیلد یادش بنداز"):
        target = message.reply_to_message.from_user
        joke = text.replace("گارفیلد یادش بنداز", "", 1).strip()

        if target and joke:
            save_joke(chat.id, target.id, target.first_name, joke)
            await message.reply_text("شوخی رو ذخیره کردم 😈")
        return

    called = (
        "گارفیلد" in text.lower()
        or "garfield" in text.lower()
    )

    replied = (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == context.bot.id
    )

    if chat.type != "private" and not called and not replied:
        return

    want_voice = bool(re.search(
        r"ویس|صوتی|با صدا|voice",
        text,
        re.IGNORECASE
    ))

    extra = ""

    jokes = get_jokes(chat.id, user.id)
    if jokes and random.random() < 0.25:
        extra += "\nشوخی ذخیره‌شده:\n" + random.choice(jokes)

    news_words = [
        "اخبار امروز", "آخرین خبر", "خبر جدید",
        "قیمت امروز", "latest news", "today news"
    ]

    if any(w in text.lower() for w in news_words):
        web = await search_web(text)
        if web:
            extra += "\nنتایج وب:\n" + web

    clean = re.sub(
        r"(?i)\bgarfield\b|گارفیلد",
        "",
        text
    ).strip()

    if not clean:
        clean = "یه چیزی بگو!"

    await context.bot.send_chat_action(
        chat_id=chat.id,
        action="typing"
    )

    answer = await ask_garfield(
        chat.id,
        user.id,
        user.first_name or "دوست",
        clean,
        extra
    )

    if answer.startswith("هر دو موتور"):
        await message.reply_text(answer)
        return

    if want_voice:
        await context.bot.send_chat_action(
            chat_id=chat.id,
            action="record_voice"
        )
        await send_garfield_voice(message, answer)
    else:
        await message.reply_text(answer)

# ================= MAIN =================

def main():
    init_db()

    if not groq_client and not gemini_client:
        raise RuntimeError("No AI API key configured!")

    if ADMIN_ID == 0:
        logging.warning("ADMIN_ID is not configured!")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("adult_on", adult_on))
    app.add_handler(CommandHandler("adult_off", adult_off))
    app.add_handler(CommandHandler("forget", forget))
    app.add_handler(CommandHandler("game", start_game))
    app.add_handler(CommandHandler("stopgame", stop_game))
    app.add_handler(CommandHandler("admin", admin_command))

    app.add_handler(CallbackQueryHandler(admin_callback))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle)
    )

    logging.info("GARFIELD STARTED")
    app.run_polling()

if __name__ == "__main__":
    main()
