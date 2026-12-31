import os
import re
import random
import asyncio
import logging
import sqlite3
from collections import defaultdict, deque

from groq import AsyncGroq
from ddgs import DDGS

from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    ContextTypes,
    filters,
)

# ---------------- CONFIG ----------------

BOT_TOKEN = os.environ["BOT_TOKEN"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]

MODEL = "openai/gpt-oss-20b"

client = AsyncGroq(api_key=GROQ_API_KEY)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)

DB = "garfield.db"

histories = defaultdict(lambda: deque(maxlen=16))
games = {}

# ---------------- DATABASE ----------------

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
        CREATE TABLE IF NOT EXISTS jokes (
            chat_id INTEGER,
            target_id INTEGER,
            target_name TEXT,
            content TEXT
        )
        """)

        con.execute("""
        CREATE TABLE IF NOT EXISTS adult_permissions (
            chat_id INTEGER,
            user_id INTEGER,
            enabled INTEGER DEFAULT 0,
            PRIMARY KEY(chat_id, user_id)
        )
        """)

def save_memory(chat_id, user_id, value):
    with db() as con:
        con.execute(
            "INSERT INTO memories VALUES (?, ?, ?)",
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
            "INSERT INTO jokes VALUES (?, ?, ?, ?)",
            (chat_id, target_id, target_name, content)
        )

def get_jokes(chat_id, target_id):
    with db() as con:
        rows = con.execute(
            "SELECT content FROM jokes WHERE chat_id=? AND target_id=?",
            (chat_id, target_id)
        ).fetchall()
    return [x[0] for x in rows]

# ---------------- PERSONALITY ----------------

PERSONALITY = """
تو گارفیلد هستی؛ یک شخصیت کارتونی باهوش، شیطون،
تخس، حاضر جواب، بامزه و کمی پررو.

با فارسی محاوره‌ای و روان حرف بزن.
اگر طرف انگلیسی حرف زد، انگلیسی جواب بده.
فارسی و انگلیسی ترکیبی را هم بفهم.

شوخی‌ها طبیعی، زیرکانه و متنوع باشند.
اهل کل‌کل، طعنه و شوخی دوپهلو باش.
مدام درباره لازانیا حرف نزن.
جواب‌ها معمولاً کوتاه و جذاب باشند.

اگر کسی ناراحت بود، با او مهربان باش.
اطلاعات و اخبار روز را حدس نزن.
هرگز ادعا نکن چیزی را می‌دانی که نمی‌دانی.

فحش و شوخی بزرگسالانه فقط وقتی مجاز است
که خود همان کاربر اجازه داده باشد.
حتی در آن حالت هم شوخی باید غیرصریح،
بدون تهدید و بدون آزار جدی باشد.
اگر کاربر خواست متوقف شود، فوراً متوقف شو.
"""

# ---------------- WEB SEARCH ----------------

async def search_web(query):
    try:
        def search():
            with DDGS() as ddgs:
                return list(ddgs.text(query, max_results=5))

        results = await asyncio.to_thread(search)

        if not results:
            return ""

        return "\n".join(
            f"{x.get('title', '')}: {x.get('body', '')}"
            for x in results
        )

    except Exception:
        logging.exception("Search error")
        return ""

# ---------------- AI ----------------

async def ask_garfield(chat_id, user_id, username, text, extra=""):
    memory = get_memories(chat_id, user_id)

    adult = adult_enabled(chat_id, user_id)

    system = PERSONALITY

    system += "\n\nنام کاربر: " + username

    if memory:
        system += "\nاطلاعاتی که کاربر خواسته به خاطر بسپاری:\n"
        system += "\n".join(memory[-20:])

    if adult:
        system += """
این کاربر اجازه شوخی بزرگسالانه و فحش دوستانه داده است.
در حد شوخی کلامی و غیرصریح آزاد هستی.
"""

    else:
        system += """
این کاربر اجازه فحش و شوخی بزرگسالانه نداده است.
مودبانه و بدون فحش جواب بده.
"""

    if extra:
        system += "\nاطلاعات کمکی:\n" + extra

    history_key = (chat_id, user_id)

    messages = [{"role": "system", "content": system}]

    messages.extend(histories[history_key])

    messages.append({
        "role": "user",
        "content": text
    })

    for attempt in range(3):
        try:
            response = await client.chat.completions.create(
                model=MODEL,
                messages=messages,
                temperature=1,
                max_completion_tokens=350,
            )

            answer = response.choices[0].message.content

            histories[history_key].append({
                "role": "user",
                "content": text
            })

            histories[history_key].append({
                "role": "assistant",
                "content": answer
            })

            return answer

        except Exception:
            logging.exception("GROQ ERROR")

            if attempt < 2:
                await asyncio.sleep(2 * (attempt + 1))

    return "اوه، مغزم هنگ کرد! یه بار دیگه امتحان کن 😼"

# ---------------- COMMANDS ----------------

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "😼 من گارفیلدم!\n\n"
        "برای صحبت اسمم رو صدا کن یا پیامم رو ریپلای کن.\n\n"
        "/help راهنما\n"
        "/adult_on اجازه شوخی بزرگسالانه\n"
        "/adult_off خاموش کردن شوخی بزرگسالانه\n"
        "/forget پاک کردن حافظه\n"
        "/game شروع بازی حدس عدد\n"
        "/stopgame توقف بازی\n\n"
        "یادگیری:\n"
        "گارفیلد یاد بگیر اسم گربه من میلو است"
    )

async def adult_on(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat

    set_adult(chat.id, user.id, True)

    await update.message.reply_text(
        "😈 باشه! اجازه شوخی بزرگسالانه رو فعال کردی. "
        "هر وقت خواستی با /adult_off خاموشش کن."
    )

async def adult_off(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat

    set_adult(chat.id, user.id, False)

    await update.message.reply_text(
        "باشه، حالت شوخی بزرگسالانه خاموش شد."
    )

async def forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat

    clear_memories(chat.id, user.id)
    histories[(chat.id, user.id)].clear()

    await update.message.reply_text(
        "حافظه مربوط به گفت‌وگوی تو پاک شد."
    )

async def start_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat

    games[(chat.id, user.id)] = random.randint(1, 20)

    await update.message.reply_text(
        "🎮 عددی بین ۱ تا ۲۰ انتخاب کردم. حدس بزن!"
    )

async def stop_game(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    chat = update.effective_chat

    games.pop((chat.id, user.id), None)

    await update.message.reply_text("بازی متوقف شد.")

# ---------------- MESSAGE HANDLER ----------------

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message

    if not message or not message.text:
        return

    user = update.effective_user
    chat = update.effective_chat
    text = message.text.strip()

    if user.is_bot:
        return

    # Learning
    if text.startswith("گارفیلد یاد بگیر"):
        memory = text.replace("گارفیلد یاد بگیر", "", 1).strip()

        if memory:
            save_memory(chat.id, user.id, memory)
            await message.reply_text("یاد گرفتم! 😼")
        return

    # Forget command in Persian
    if text in ["گارفیلد فراموش کن", "گارفیلد حافظه رو پاک کن"]:
        clear_memories(chat.id, user.id)
        histories[(chat.id, user.id)].clear()
        await message.reply_text("فراموش کردم.")
        return

    # Number game
    game_key = (chat.id, user.id)

    if game_key in games:
        if text.isdigit():
            guess = int(text)
            answer = games[game_key]

            if guess == answer:
                await message.reply_text("آفرین! بردی 🏆")
                games.pop(game_key, None)

            elif guess < answer:
                await message.reply_text("بالاتر برو 😼")

            else:
                await message.reply_text("پایین‌تر بیا!")

            return

    # Save joke for replied person
    if message.reply_to_message and text.startswith("گارفیلد یادش بنداز"):
        target = message.reply_to_message.from_user

        if target:
            joke = text.replace("گارفیلد یادش بنداز", "", 1).strip()

            if joke:
                save_joke(chat.id, target.id, target.first_name, joke)
                await message.reply_text("این شوخی رو برایش نگه داشتم 😈")

        return

    # Invoke detection
    called = (
        "گارفیلد" in text.lower()
        or "garfield" in text.lower()
    )

    replied_to_bot = (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == context.bot.id
    )

    if chat.type != "private" and not called and not replied_to_bot:
        return

    # Stored jokes
    jokes = get_jokes(chat.id, user.id)

    extra = ""

    if jokes and random.random() < 0.25:
        extra = "شوخی ذخیره‌شده درباره این کاربر:\n" + random.choice(jokes)

    # Web search for current information
    news_words = [
        "اخبار امروز",
        "آخرین خبر",
        "خبر جدید",
        "قیمت امروز",
        "latest news",
        "today news",
    ]

    if any(word in text.lower() for word in news_words):
        web_result = await search_web(text)
        if web_result:
            extra += "\nنتایج جست‌وجوی اینترنت:\n" + web_result

    # Remove invocation word
    clean_text = re.sub(
        r"(?i)\bgarfield\b|گارفیلد",
        "",
        text
    ).strip()

    if not clean_text:
        clean_text = "یه چیزی بگو."

    await context.bot.send_chat_action(
        chat_id=chat.id,
        action="typing"
    )

    answer = await ask_garfield(
        chat.id,
        user.id,
        user.first_name,
        clean_text,
        extra
    )

    await message.reply_text(answer)

# ---------------- MAIN ----------------

def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("adult_on", adult_on))
    app.add_handler(CommandHandler("adult_off", adult_off))
    app.add_handler(CommandHandler("forget", forget))
    app.add_handler(CommandHandler("game", start_game))
    app.add_handler(CommandHandler("stopgame", stop_game))

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle)
    )

    logging.info("Garfield is running...")

    app.run_polling()

if __name__ == "__main__":
    main()
