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
