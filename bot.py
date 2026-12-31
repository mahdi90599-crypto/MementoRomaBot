import os
import re
import random
import asyncio
import logging
from collections import defaultdict, deque

from groq import AsyncGroq
from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters,
)
from ddgs import DDGS

# تنظیمات
BOT_TOKEN = os.environ["BOT_TOKEN"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]

client = AsyncGroq(api_key=GROQ_API_KEY)
MODEL = "openai/gpt-oss-20b"

logging.basicConfig(level=logging.INFO)

# حافظه موقت گفتگوها
histories = defaultdict(lambda: deque(maxlen=16))

# بازی‌های فعال گروه‌ها
games = {}

# احتمال ورود خودکار گارفیلد به بحث
AUTO_REPLY_CHANCE = 0.07

PERSONALITY = """
تو گارفیلد هستی؛ یک گربه کارتونی تنبل، شکمو،
غرغرو، تخس، حاضر جواب و باهوش.

با فارسی محاوره‌ای و طبیعی حرف بزن.
شوخ‌طبع باش، کل‌کل کن و گاهی طعنه بزن.
با اعضای گروه دوست شو و اسمشان را به خاطر بسپار.
جواب‌ها کوتاه، جذاب و متنوع باشند.
خودت را یک ربات معرفی نکن.
اگر کسی ناراحت بود، مهربان و همدل باش.
توهین سنگین و آزاردهنده نکن.
عاشق لازانیا و خوابیدن هستی.
هیچ‌وقت از شخصیت گارفیلد خارج نشو.
اگر درباره اتفاقات جدید پرسیدند، اطلاعات را حدس نزن.
"""

RIDDLES = [
    ("آن چیست که هرچه از آن برداری بزرگ‌تر می‌شود؟", "چاله"),
    ("آن چیست که دندان دارد ولی غذا نمی‌خورد؟", "شانه"),
    ("آن چیست که همیشه می‌آید ولی هیچ‌وقت نمی‌رسد؟", "فردا"),
    ("آن چیست که پا ندارد ولی راه می‌رود؟", "ساعت"),
]

def normalize(text):
    text = text.replace("ي", "ی").replace("ك", "ک")
    text = text.replace("‌", " ")
    return text.lower().strip()

async def search_web(query):
    try:
        def do_search():
            return list(DDGS().text(query, max_results=5))

        results = await asyncio.to_thread(do_search)

        if not results:
            return "نتیجه‌ای پیدا نشد."

        return "\n".join(
            f"- {item.get('title', '')}: {item.get('body', '')}"
            for item in results
        )
    except Exception:
        return "فعلاً جست‌وجوی اینترنتی در دسترس نیست."

async def ask_garfield(chat_id, user_name, user_text, web_info=""):
    history = histories[chat_id]

    messages = [
        {"role": "system", "content": PERSONALITY}
    ]

    if web_info:
        messages.append({
            "role": "system",
            "content": (
                "اطلاعات جست‌وجوی اینترنتی زیر را بررسی کن. "
                "فقط بر اساس آن‌ها درباره اخبار روز جواب بده:\n"
                + web_info
            )
        })

    messages.extend(list(history))
    messages.append({
        "role": "user",
        "content": f"{user_name}: {user_text}"
    })

    try:
        response = await client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.9,
            max_tokens=350,
        )

        answer = response.choices[0].message.content.strip()

        history.append({
            "role": "user",
            "content": f"{user_name}: {user_text}"
        })
        history.append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except Exception as error:
        logging.error("Groq error: %s", error)
        return "مغزم هنگ کرد! یه بار دیگه امتحان کن 😾"

async def handle_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not message.text or not user:
        return

    if user.is_bot:
        return

    text = message.text.strip()
    normalized = normalize(text)
    chat_id = chat.id

    user_name = user.first_name or "دوست من"

    # بازی معما
    if "معما بگو" in normalized:
        question, answer = random.choice(RIDDLES)
        games[chat_id] = {
            "type": "riddle",
            "answer": normalize(answer)
        }
        await message.reply_text(
            "خب نابغه‌ها! 😼\n" + question
        )
        return

    # پاسخ به معما
    if chat_id in games and games[chat_id]["type"] == "riddle":
        if normalized == games[chat_id]["answer"]:
            games.pop(chat_id, None)
            await message.reply_text(
                f"آفرین {user_name}! 😹 "
                "بالاخره یکی توی این گروه مغز داره!"
            )
            return

    # بازی حدس عدد
    if "حدس عدد" in normalized or "بازی کنیم" in normalized:
        number = random.randint(1, 20)
        games[chat_id] = {
            "type": "number",
            "answer": str(number)
        }
        await message.reply_text(
            "بازی شروع شد! 😼\n"
            "یه عدد بین ۱ تا ۲۰ انتخاب کردم.\n"
            "حدس بزن ببینم چقدر باهوشی!"
        )
        return

    if chat_id in games and games[chat_id]["type"] == "number":
        if normalized.isdigit():
            guess = int(normalized)
            answer = int(games[chat_id]["answer"])

            if guess == answer:
                games.pop(chat_id, None)
                await message.reply_text(
                    f"درست گفتی {user_name}! 😹"
                )
            elif guess < answer:
                await message.reply_text("بالاتر برو! 😼")
            else:
                await message.reply_text("پایین‌تر بیا! 🙄")
            return

    # بازی اسم فامیل
    if "اسم فامیل" in normalized:
        letter = random.choice(list("ابپتجسشکملنر"))
        await message.reply_text(
            f"اسم‌فامیل شروع شد! 😼\n"
            f"حرف امروز: «{letter}»\n"
            "۳۰ ثانیه وقت دارید!"
        )
        return

    # تشخیص صدا زدن گارفیلد
    called = "گارفیلد" in normalized

    # پیام ریپلای به خود ربات
    replied_to_bot = False
    if message.reply_to_message:
        replied_user = message.reply_to_message.from_user
        if replied_user and replied_user.id == context.bot.id:
            replied_to_bot = True

    # در گروه گاهی خودکار وارد بحث شود
    is_group = chat.type in ("group", "supergroup")

    if is_group and not called and not replied_to_bot:
        if random.random() > AUTO_REPLY_CHANCE:
            return

    # حذف اسم گارفیلد از متن برای فهم بهتر
    clean_text = re.sub(
        r"گارفیلد",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    if not clean_text:
        clean_text = "سلام گارفیلد!"

    # جست‌وجوی اینترنتی برای سؤال‌های روز
    web_info = ""
    current_topics = [
        "امروز", "امروز چه خبر", "اخبار", "جدیدترین",
        "قیمت امروز", "نتیجه بازی", "الان", "آخرین خبر",
        "امروز چندمه", "چه اتفاقی"
    ]

    if any(topic in normalized for topic in current_topics):
        web_info = await search_web(clean_text)

    answer = await ask_garfield(
        chat_id,
        user_name,
        clean_text,
        web_info
    )

    await message.reply_text(answer)

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )

    print("Garfield is running...")
    app.run_polling()

if __name__ == "__main__":
    main()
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
    ContextTypes,
    filters,
)

BOT_TOKEN = os.environ["BOT_TOKEN"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]

MODEL = "openai/gpt-oss-20b"
client = AsyncGroq(api_key=GROQ_API_KEY)

logging.basicConfig(level=logging.INFO)

DB = "garfield.db"
histories = defaultdict(lambda: deque(maxlen=16))
games = {}

PERSONALITY = """
تو گارفیلد هستی؛ یک شخصیت کارتونی باهوش، شیطون،
تخس، حاضر جواب، بامزه و کمی پررو.

با فارسی محاوره‌ای و روان حرف بزن.
اگر طرف انگلیسی حرف زد، انگلیسی جواب بده.
اگر فارسی و انگلیسی را ترکیب کرد، هر دو را بفهم.

شوخی‌هایت زیرکانه، طبیعی و متنوع باشند.
اهل کل‌کل، طعنه، شوخی دوپهلو و لاس‌زدن دوستانه باش.
شوخی مثبت ۱۸ فقط در حد شوخی کلامی و غیرصریح باشد.
شوخی تکراری، بی‌مزه و بی‌ربط نکن.
مدام درباره غذا و لازانیا حرف نزن.
اگر کسی ناراحت بود، مهربان و همدل باش.
با اعضای گروه تعامل طبیعی داشته باش.
جواب‌ها معمولاً کوتاه و واضح باشند.
اطلاعات و خبرهای روز را حدس نزن.
هرگز ادعا نکن چیزی را می‌دانی که نمی‌دانی.
"""

def db():
    return sqlite3.connect(DB)

def init_db():
    with db() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS memories (
            chat_id INTEGER,
            user_id INTEGER,
            username TEXT,
            kind TEXT,
            value TEXT,
            PRIMARY KEY(chat_id, user_id, kind)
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

def normalize(text):
    return text.lower().replace("ي", "ی").replace("ك", "ک").strip()

def save_memory(chat_id, user_id, username, kind, value):
    with db() as con:
        con.execute("""
        INSERT OR REPLACE INTO memories
        VALUES (?, ?, ?, ?, ?)
        """, (chat_id, user_id, username, kind, value))

def get_memory(chat_id, user_id):
    with db() as con:
        rows = con.execute("""
        SELECT kind, value FROM memories
        WHERE chat_id=? AND user_id=?
        """, (chat_id, user_id)).fetchall()
    return rows

def save_joke(chat_id, target_id, target_name, content):
    with db() as con:
        con.execute("""
        INSERT INTO jokes VALUES (?, ?, ?, ?)
        """, (chat_id, target_id, target_name, content))

def get_jokes(chat_id, target_id):
    with db() as con:
        rows = con.execute("""
        SELECT content FROM jokes
        WHERE chat_id=? AND target_id=?
        """, (chat_id, target_id)).fetchall()
    return [r[0] for r in rows]

def delete_jokes(chat_id, target_id):
    with db() as con:
        con.execute("""
        DELETE FROM jokes WHERE chat_id=? AND target_id=?
        """, (chat_id, target_id))

async def search_web(query):
    try:
        def search():
            return list(DDGS().text(query, max_results=5))

        results = await asyncio.to_thread(search)
        if not results:
            return ""

        return "\n".join(
            f"{x.get('title', '')}: {x.get('body', '')}"
            for x in results
        )
    except Exception as e:
        logging.warning("Search error: %s", e)
        return ""

async def ask_garfield(chat_id, user, text, extra=""):
    history = histories[chat_id]

    memories = get_memory(chat_id, user.id)
    memory_text = "\n".join(
        f"{kind}: {value}" for kind, value in memories
    )

    messages = [
        {"role": "system", "content": PERSONALITY}
    ]

    if memory_text:
        messages.append({
            "role": "system",
            "content": "اطلاعاتی که درباره این عضو یاد گرفته‌ای:\n" + memory_text
        })

    if extra:
        messages.append({
            "role": "system",
            "content": "اطلاعات جست‌وجو:\n" + extra
        })

    messages.extend(list(history))
    messages.append({
        "role": "user",
        "content": f"{user.first_name}: {text}"
    })

    try:
        response = await client.chat.completions.create(
            model=MODEL,
            messages=messages,
            temperature=0.85,
            max_tokens=350,
        )

        answer = response.choices[0].message.content.strip()

        history.append({
            "role": "user",
            "content": f"{user.first_name}: {text}"
        })
        history.append({
            "role": "assistant",
            "content": answer
        })

        return answer

    except Exception:
        logging.exception("AI error")
        return "یه لحظه مغزم هنگ کرد! دوباره بگو 😾"

async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat

    if not message or not message.text or not user or user.is_bot:
        return

    text = message.text.strip()
    msg = normalize(text)
    chat_id = chat.id
    name = user.first_name or "دوست من"

    # نمایش راهنما
    if msg in ["/help", "گارفیلد راهنما", "گارفیلد کمک"]:
        await message.reply_text(
            "😼 من گارفیلدم!\n\n"
            "گارفیلد معما بگو\n"
            "گارفیلد بازی کنیم\n"
            "گارفیلد حدس عدد\n"
            "گارفیلد اخبار امروز\n"
            "گارفیلد یاد بگیر ...\n"
            "گارفیلد اینو فراموش کن\n"
            "گارفیلد اسم من چیه؟"
        )
        return

    # یادگیری لقب یا اطلاعات
    learn = re.match(
        r"گارفیلد\s+یاد\s+بگیر\s+(?:اسم|لقب)\s+من\s+(?:رو|را)?\s*(.+)",
        msg
    )

    if learn:
        value = learn.group(1).strip()
        save_memory(chat_id, user.id, user.username or "", "لقب", value)
        await message.reply_text("ثبت شد! ببین چه حافظه‌ای دارم 😼")
        return

    learn = re.match(
        r"گارفیلد\s+یاد\s+بگیر\s+(.+)",
        msg
    )

    if learn:
        value = learn.group(1).strip()
        if len(value) > 250:
            await message.reply_text("این یکی خیلی طولانیه!")
            return
        save_memory(chat_id, user.id, user.username or "", "یادداشت", value)
        await message.reply_text("یاد گرفتم! حالا ببینم یادم می‌مونه یا نه 😼")
        return

    if msg in ["گارفیلد اینو فراموش کن", "گارفیلد فراموش کن"]:
        with db() as con:
            con.execute(
                "DELETE FROM memories WHERE chat_id=? AND user_id=?",
                (chat_id, user.id)
            )
        await message.reply_text("باشه، اطلاعات ذخیره‌شده‌ات پاک شد.")
        return

    # یادگیری شوخی برای فرد دیگر با ریپلای
    if msg.startswith("گارفیلد بهش بگو ") and message.reply_to_message:
        target = message.reply_to_message.from_user
        if not target or target.is_bot:
            await message.reply_text("این شخص رو نمی‌تونم تشخیص بدم.")
            return

        joke = text[len("گارفیلد بهش بگو "):].strip()
        if not joke or len(joke) > 200:
            await message.reply_text("جمله کوتاه‌تری بده.")
            return

        save_joke(chat_id, target.id, target.first_name, joke)
        await message.reply_text(
            f"باشه! برای {target.first_name} ذخیره کردم 😼"
        )
        return

    # نمایش بازی معما
    if "معما بگو" in msg:
        riddles = [
            ("آن چیست که هرچه از آن برداری بزرگ‌تر می‌شود؟", "چاله"),
            ("دندان دارد ولی غذا نمی‌خورد؟", "شانه"),
            ("همیشه می‌آید ولی نمی‌رسد؟", "فردا"),
        ]
        q, a = random.choice(riddles)
        games[chat_id] = {"type": "riddle", "answer": normalize(a)}
        await message.reply_text("ببینم کی باهوشه! 😼\n" + q)
        return

    if chat_id in games:
        game = games[chat_id]
        if game["type"] == "riddle" and msg == game["answer"]:
            games.pop(chat_id, None)
            await message.reply_text(f"آفرین {name}! 😹")
            return

        if game["type"] == "number" and msg.isdigit():
            guess = int(msg)
            answer = game["answer"]
            if guess == answer:
                games.pop(chat_id, None)
                await message.reply_text("درست گفتی! بالاخره 😹")
            elif guess < answer:
                await message.reply_text("بالاتر! 😼")
            else:
                await message.reply_text("پایین‌تر! 🙄")
            return

    if "حدس عدد" in msg or "بازی کنیم" in msg:
        games[chat_id] = {
            "type": "number",
            "answer": random.randint(1, 20)
        }
        await message.reply_text("یک عدد بین ۱ تا ۲۰ انتخاب کردم. حدس بزن!")
        return

    # شوخی اختصاصی ذخیره‌شده برای عضو
    jokes = get_jokes(chat_id, user.id)
    if jokes and random.random() < 0.35:
        await message.reply_text(random.choice(jokes))
        return

    # تشخیص صدا زدن ربات
    called = "گارفیلد" in msg
    replied = (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == context.bot.id
    )

    is_group = chat.type in ("group", "supergroup")

    if is_group and not called and not replied:
        if random.random() > 0.06:
            return

    clean = re.sub(r"گارفیلد", "", text, flags=re.IGNORECASE).strip()
    if not clean:
        clean = "سلام!"

    # اطلاعات روز
    extra = ""
    keywords = [
        "اخبار", "امروز", "جدیدترین", "آخرین خبر",
        "قیمت امروز", "نتیجه بازی", "what happened",
        "latest news", "today", "current price"
    ]

    if any(k in msg for k in keywords):
        extra = await search_web(clean)

    answer = await ask_garfield(chat_id, user, clean, extra)
    await message.reply_text(answer)

def main():
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle)
    )

    print("Garfield is running!")
    app.run_polling()

if __name__ == "__main__":
    main()
