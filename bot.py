import os
import logging
from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    ContextTypes,
    filters
)
from groq import AsyncGroq

logging.basicConfig(level=logging.INFO)

groq = AsyncGroq(
    api_key=os.environ["GROQ_API_KEY"]
)

async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if not message or not message.text:
        return

    bot_info = await context.bot.get_me()
    username = bot_info.username

    mentioned = f"@{username}".lower() in message.text.lower()
    replied = (
        message.reply_to_message
        and message.reply_to_message.from_user
        and message.reply_to_message.from_user.id == bot_info.id
    )

    if not (mentioned or replied):
        return

    prompt = message.text.replace(f"@{username}", "").strip()

    if not prompt and message.reply_to_message:
        prompt = message.reply_to_message.text or "سلام"

    try:
        response = await groq.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "system",
                    "content": "تو MementoRomaBot هستی. فارسی، دوستانه و هوشمند پاسخ بده."
                },
                {
                    "role": "user",
                    "content": prompt
                }
            ]
        )

        answer = response.choices[0].message.content
        await message.reply_text(answer or "جوابی پیدا نکردم.")

    except Exception as e:
        logging.exception(e)
        await message.reply_text("فعلاً مشکلی پیش اومده. دوباره امتحان کن.")

def main():
    token = os.environ["BOT_TOKEN"]

    app = Application.builder().token(token).build()

    app.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, chat)
    )

    app.run_polling()

if __name__ == "__main__":
    main()
