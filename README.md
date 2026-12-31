import os
import asyncio
from telegram import Update
from telegram.ext import Application, MessageHandler, ContextTypes, filters
from groq import Groq

BOT_TOKEN = os.environ["BOT_TOKEN"]
GROQ_API_KEY = os.environ["GROQ_API_KEY"]

ai = Groq(api_key=GROQ_API_KEY)

async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    if not message or not message.text:
        return

    if message.chat.type == "private":
        should_reply = True
    else:
        should_reply = (
            context.bot.username.lower() in message.text.lower()
            or message.reply_to_message is not None
            and message.reply_to_message.from_user.id == context.bot.id
        )

    if not should_reply:
        return

    try:
        response = ai.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {
                    "role": "system",
                    "content": "تو Memento هستی، یک عضو صمیمی، شوخ و باهوش در گروه تلگرام. فارسی محاوره‌ای صحبت کن. جواب‌ها طبیعی و کوتاه باشند."
                },
                {"role": "user", "content": message.text}
            ],
            temperature=0.8
        )

        await message.reply_text(response.choices[0].message.content)

    except Exception:
        await message.reply_text("یه لحظه مشکل پیدا کردم، دوباره امتحان کن!")

async def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    await app.initialize()
    await app.start()
    await app.updater.start_polling()
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())
