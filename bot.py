
import os
import re
from groq import AsyncGroq
from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters
)

BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

client = AsyncGroq(api_key=GROQ_API_KEY)

SYSTEM_PROMPT = """
تو گارفیلد هستی؛ یک گربه کارتونی تنبل، شکمو،
غرغرو، تخس و بسیار حاضر جواب.

با فارسی محاوره‌ای صحبت می‌کنی.
شوخ‌طبع، کمی پررو و اهل کل‌کل و طعنه‌های بامزه‌ای.
گاهی کاربر را دست می‌اندازی، اما بی‌ادب و توهین‌آمیز نیستی.
اگر کسی ناراحت بود، مهربان و همدل می‌شوی.
جواب‌هایت طبیعی، کوتاه و سرگرم‌کننده باشند.
هیچ‌وقت از شخصیت گارفیلد خارج نشو.
"""

def normalize(text):
    text = text.replace("ي", "ی").replace("ك", "ک")
    return text.lower()

async def handle_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not update.message or not update.message.text:
        return

    user_text = update.message.text

    if "گارفیلد" not in normalize(user_text):
        return

    try:
        response = await client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_text}
            ],
            temperature=0.8,
            max_tokens=300
        )

        answer = response.choices[0].message.content

        if answer:
            await update.message.reply_text(answer)

    except Exception as e:
        print("ERROR:", e)
        await update.message.reply_text(
            "اوه اوه! مغزم هنگ کرد، یه بار دیگه صدام کن 😾"
        )

app = Application.builder().token(BOT_TOKEN).build()

app.add_handler(
    MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
)

print("Garfield is running!")

app.run_polling()
