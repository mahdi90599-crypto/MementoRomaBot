import os
import logging

from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters,
)
from groq import AsyncGroq

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

client = AsyncGroq(api_key=GROQ_API_KEY)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message

    if not message or not message.text:
        return

    bot_username = context.bot.username

    if f"@{bot_username}" not in message.text and not message.reply_to_message:
        return

    question = message.text.replace(f"@{bot_username}", "").strip()

    if not question and message.reply_to_message:
        question = message.reply_to_message.text or ""

    try:
        response = await client.chat.completions.create(
            model="openai/gpt-oss-20b",
            messages=[
                {
                    "role": "system",
                    "content": "تو یک دستیار فارسی زبان هستی. دوستانه، دقیق و مفید پاسخ بده."
                },
                {
                    "role": "user",
                    "content": question
                }
            ]
        )

        answer = response.choices[0].message.content
        await message.reply_text(answer or "پاسخی دریافت نشد.")

    except Exception:
        logging.exception("Groq API error")
        await message.reply_text(
            "فعلاً مشکلی پیش اومده. دوباره امتحان کن."
        )


def main():
    if not BOT_TOKEN or not GROQ_API_KEY:
        raise ValueError("BOT_TOKEN یا GROQ_API_KEY تنظیم نشده است.")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
    )

    app.run_polling()


if __name__ == "__main__":
    main()
