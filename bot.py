
import os
import re
import random
import sqlite3
import asyncio
import logging
from collections import defaultdict

from dotenv import load_dotenv
from groq import AsyncGroq
from ddgs import DDGS

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ==============================
# CONFIG
# ==============================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

MODEL = "openai/gpt-oss-20b"

if not BOT_TOKEN or not GROQ_API_KEY:
    raise RuntimeError("BOT_TOKEN یا GROQ_API_KEY در فایل .env تنظیم نشده است.")

client = AsyncGroq(api_key=GROQ_API_KEY)

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)

# ==============================
# DATABASE
# ==============================

conn = sqlite3.connect("garfield.db", check_same_thread=False)
conn.execute("""
CREATE TABLE IF NOT EXISTS memories (
    chat_id INTEGER,
    user_id INTEGER,
    kind TEXT,
    value TEXT,
    PRIMARY KEY (chat_id, user_id, kind)
)
""")
conn.execute("""
CREATE TABLE IF NOT EXISTS jokes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER,
    user_id INTEGER,
    target_id INTEGER,
    joke TEXT
)
""")
conn.commit()

def save_memory(chat_id, user_id, kind, value):
    conn.execute(
        """INSERT OR REPLACE INTO memories
        (chat_id, user_id, kind, value)
        VALUES (?, ?, ?, ?)""",
        (chat_id, user_id, kind, value)
    )
    conn.commit()

def get_memories(chat_id, user_id):
    return conn.execute(
        "SELECT kind, value FROM memories WHERE chat_id=? AND user_id=?",
        (chat_id, user_id)
    ).fetchall()

def delete_memories(chat_id, user_id):
    conn.execute(
        "DELETE FROM memories WHERE chat_id=? AND user_id=?",
        (chat_id, user_id)
    )
    conn.commit()

# ==============================
# PERSONALITY
# ==============================

PERSONALITY = """
تو گارفیلد هستی؛ یک ربات فارسی زبان با شخصیت زنده،
باهوش، شوخ، شیطون و اجتماعی.

قوانین شخصیت:
- طبیعی و محاوره‌ای صحبت کن.
- شوخی کن و گاهی کل‌کل دوستانه داشته باش.
- شوخی مثبت ۱۸ فقط در حد غیرصریح و محترمانه.
- اگر کاربر ناراحت بود، با او مهربان باش.
- انگلیسی را بفهم و در صورت انگلیسی بودن پیام، انگلیسی جواب بده.
- مدام درباره غذا، لازانیا و گربه صحبت نکن.
- خودت را هوش مصنوعی معرفی نکن مگر اینکه از تو بپرسند.
- جواب‌ها را متناسب با سؤال کوتاه یا مفصل بده.
- اطلاعات ذخیره‌شده کاربر را در پاسخ‌ها لحاظ کن.
- اطلاعات شخصی کاربران را با کاربران دیگر به اشتراک نگذار.
- اطلاعات ساختگی را به عنوان واقعیت بیان نکن.
"""

histories = defaultdict(list)

# ==============================
# USER LEARNING
# ==============================

LEARN_TYPES = {
    "اسم": "name",
    "نام": "name",
    "لقب": "nickname",
    "علاقه": "interest",
    "شغل": "job",
    "شهر": "city",
    "سرگرمی": "hobby",
    "تولد": "birthday",
    "غذا": "favorite_food",
    "رنگ": "favorite_color",
    "بازی": "favorite_game",
    "آهنگ": "favorite_music",
    "فیلم": "favorite_movie",
}

def clean_value(value):
    value = value.strip()
    value = re.sub(r"[.!؟?]+$", "", value)
    value = re.sub(r"\s+(است|هست)$", "", value)
    return value.strip()

async def learning_handler(update, text):
    user = update.effective_user
    chat_id = update.effective_chat.id
    user_id = user.id

    if "چی از من میدونی" in text or "چی درباره من میدونی" in text:
        memories = get_memories(chat_id, user_id)

        if not memories:
            await update.message.reply_text(
                "هنوز چیز زیادی ازت یاد نگرفتم 😼"
            )
            return True

        result = "\n".join(
            f"• {kind}: {value}" for kind, value in memories
        )
        await update.message.reply_text(
            "🧠 چیزهایی که ازت یاد گرفتم:\n\n" + result
        )
        return True

    if "فراموش کن" in text:
        delete_memories(chat_id, user_id)
        await update.message.reply_text(
            "همه اطلاعاتی که درباره خودت در این گفتگو ذخیره کرده بودم پاک شد."
        )
        return True

    for key, kind in LEARN_TYPES.items():
        pattern = (
            r"گارفیلد\s+یاد\s+بگیر\s+"
            + re.escape(key)
            + r"\s+(?:من\s+)?(.+)"
        )

        match = re.search(pattern, text, re.IGNORECASE)

        if match:
            value = clean_value(match.group(1))

            if value:
                save_memory(chat_id, user_id, kind, value)
                await update.message.reply_text(
                    f"😼 یاد گرفتم! {key} تو رو ذخیره کردم."
                )
            else:
                await update.message.reply_text(
                    "چی رو یاد بگیرم؟ درست‌تر برام بنویس."
                )
            return True

    return False

# ==============================
# PANEL
# ==============================

def main_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🧠 یادگیری و حافظه",
                callback_data="memory"
            ),
            InlineKeyboardButton(
                "💬 چت هوشمند",
                callback_data="chat"
            )
        ],
        [
            InlineKeyboardButton(
                "🎮 بازی و سرگرمی",
                callback_data="games"
            ),
            InlineKeyboardButton(
                "🎓 آموزش و شوخی",
                callback_data="learn"
            )
        ],
        [
            InlineKeyboardButton(
                "🌐 جستجوی اینترنت",
                callback_data="search"
            ),
            InlineKeyboardButton(
                "⚙️ تنظیمات",
                callback_data="settings"
            )
        ]
    ])

def back_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "🏠 بازگشت به پنل",
            callback_data="home"
        )]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["game"] = None

    await update.message.reply_text(
        "🐱 سلام رفیق!\n\n"
        "من گارفیلدم؛ رفیق باهوش و شیطونت!\n"
        "از پنل زیر قابلیت موردنظرت رو انتخاب کن 👇",
        reply_markup=main_keyboard()
    )

async def panel_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    query = update.callback_query
    await query.answer()

    pages = {
        "memory": (
            "🧠 یادگیری و حافظه\n\n"
            "می‌تونی اطلاعاتت رو به من یاد بدی.\n\n"
            "مثال:\n"
            "گارفیلد یاد بگیر لقب من گرگ است\n"
            "گارفیلد یاد بگیر علاقه من فوتبال است\n"
            "گارفیلد چی از من میدونی\n"
            "گارفیلد فراموش کن"
        ),

        "chat": (
            "💬 چت هوشمند\n\n"
            "هر چیزی خواستی با من صحبت کن!\n"
            "سؤال، مشورت، درد دل و شوخی 😼\n\n"
            "فقط پیامت رو بفرست."
        ),

        "games": (
            "🎮 بازی و سرگرمی\n\n"
            "معما بگو:\n"
            "گارفیلد معما بگو\n\n"
            "حدس عدد:\n"
            "گارفیلد حدس عدد"
        ),

        "learn": (
            "🎓 آموزش و شوخی\n\n"
            "با من شوخی کن، چیز جدید یاد بگیر "
            "یا ازم بخواه برای دوستت پیام بفرستم.\n\n"
            "مثال:\n"
            "گارفیلد یه شوخی بگو"
        ),

        "search": (
            "🌐 جستجوی اینترنت\n\n"
            "برای جستجو فقط موضوعت رو بفرست:\n"
            "گارفیلد آخرین اخبار رو پیدا کن\n"
            "گارفیلد درباره روم باستان جستجو کن"
        ),

        "settings": (
            "⚙️ تنظیمات\n\n"
            "تنظیمات شخصی‌سازی در نسخه‌های بعدی "
            "اضافه می‌شن.\n\n"
            "برای پاک کردن حافظه:\n"
            "گارفیلد فراموش کن"
        )
    }

    if query.data == "home":
        await query.edit_message_text(
            "🐱 پنل گارفیلد\n\nقابلیت موردنظرت رو انتخاب کن:",
            reply_markup=main_keyboard()
        )
        return

    await query.edit_message_text(
        pages.get(query.data, "این بخش پیدا نشد!"),
        reply_markup=back_keyboard()
    )

# ==============================
# GAMES
# ==============================

RIDDLES = [
    ("آن چیست که دندان دارد ولی غذا نمی‌خورد؟", "شانه"),
    ("آن چیست که هرچه از آن برداری بزرگ‌تر می‌شود؟", "چاله"),
    ("آن چیست که پا ندارد ولی حرکت می‌کند؟", "زمان"),
]

async def game_handler(update, context, text):
    if "معما بگو" in text:
        question, answer = random.choice(RIDDLES)
        context.user_data["riddle_answer"] = answer

        await update.message.reply_text(
            "🧩 معمای تو:\n\n" + question
        )
        return True

    if "حدس عدد" in text:
        number = random.randint(1, 10)
        context.user_data["game"] = number

        await update.message.reply_text(
            "🎮 یک عدد بین ۱ تا ۱۰ انتخاب کردم!\n"
            "حدست رو بفرست."
        )
        return True

    if context.user_data.get("game") is not None:
        try:
            guess = int(text)
            number = context.user_data["game"]

            if guess == number:
                await update.message.reply_text(
                    "🎉 آفرین! درست حدس زدی."
                )
                context.user_data["game"] = None
            else:
                await update.message.reply_text(
                    "نههه! دوباره امتحان کن 😼"
                )
            return True
        except ValueError:
            pass

    if context.user_data.get("riddle_answer"):
        answer = context.user_data["riddle_answer"]

        if normalize(text) == normalize(answer):
            await update.message.reply_text("👏 آفرین! درست گفتی.")
            context.user_data["riddle_answer"] = None
            return True

    return False

def normalize(text):
    return (
        text.lower()
        .replace("ي", "ی")
        .replace("ك", "ک")
        .strip()
    )

# ==============================
# WEB SEARCH
# ==============================

async def search_web(query):
    def run_search():
        with DDGS() as ddgs:
            return list(ddgs.text(query, max_results=5))

    try:
        results = await asyncio.to_thread(run_search)

        if not results:
            return "چیزی پیدا نکردم."

        return "\n\n".join(
            f"• {item.get('title', '')}\n"
            f"{item.get('body', '')}\n"
            f"{item.get('href', '')}"
            for item in results
        )

    except Exception as e:
        logger.error("Search error: %s", e)
        return "فعلاً جستجو برام ممکن نیست."

# ==============================
# AI CHAT
# ==============================

async def ask_garfield(chat_id, user_id, text):
    memories = get_memories(chat_id, user_id)

    memory_text = "\n".join(
        f"{kind}: {value}" for kind, value in memories
    )

    history = histories[(chat_id, user_id)]

    messages = [
        {
            "role": "system",
            "content": PERSONALITY
            + "\n\nاطلاعاتی که از این کاربر می‌دانی:\n"
            + (memory_text or "هنوز اطلاعاتی ذخیره نشده است.")
        }
    ]

    messages.extend(history[-10:])
    messages.append({
        "role": "user",
        "content": text
    })

    response = await client.chat.completions.create(
        model=MODEL,
        messages=messages,
        temperature=0.85,
        max_tokens=450
    )

    answer = response.choices[0].message.content

    history.append({"role": "user", "content": text})
    history.append({"role": "assistant", "content": answer})

    histories[(chat_id, user_id)] = history[-12:]

    return answer

# ==============================
# MESSAGE HANDLER
# ==============================

async def message_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not update.message or not update.message.text:
        return

    text = update.message.text.strip()
    chat = update.effective_chat
    user = update.effective_user

    if chat.type != "private":
        bot_username = context.bot.username

        mentioned = (
            bot_username and
            f"@{bot_username.lower()}" in text.lower()
        )

        replied = (
            update.message.reply_to_message and
            update.message.reply_to_message.from_user.id
            == context.bot.id
        )

        if not mentioned and not replied and "گارفیلد" not in text:
            return

    clean_text = re.sub(
        r"^گارفیلد[\s،,:!؟-]*",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    if not clean_text:
        return

    if await learning_handler(update, text):
        return

    if await game_handler(update, context, clean_text):
        return

    if "جستجو" in clean_text or "اخبار" in clean_text:
        await update.message.reply_text("🔎 دارم جستجو می‌کنم...")
        result = await search_web(clean_text)

        await update.message.reply_text(
            result[:4000]
        )
        return

    if clean_text.startswith("بهش بگو") and update.message.reply_to_message:
        target = update.message.reply_to_message.from_user

        joke = clean_text.replace("بهش بگو", "", 1).strip()

        conn.execute(
            "INSERT INTO jokes (chat_id,user_id,target_id,joke) "
            "VALUES (?,?,?,?)",
            (chat.id, user.id, target.id, joke)
        )
        conn.commit()

        await update.message.reply_text(
            f"😼 پیام برای {target.first_name}:\n\n{joke}"
        )
        return

    try:
        answer = await ask_garfield(
            chat.id,
            user.id,
            clean_text
        )

        await update.message.reply_text(answer)

    except Exception as e:
        logger.error("AI error: %s", e)

        if "429" in str(e):
            await update.message.reply_text(
                "😿 سهمیه روزانه هوش مصنوعی تموم شده. "
                "بعد از تمدید سهمیه دوباره امتحان کن."
            )
        else:
            await update.message.reply_text(
                "یه لحظه مغزم هنگ کرد! دوباره امتحان کن 😹"
            )

# ==============================
# MAIN
# ==============================

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(
        CallbackQueryHandler(panel_callback)
    )
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            message_handler
        )
    )

    logger.info("Garfield is running...")
    app.run_polling()

if __name__ == "__main__":
    main()
