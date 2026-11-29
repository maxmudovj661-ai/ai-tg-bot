import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN muhit o'zgaruvchisi topilmadi.")
if not GROQ_API_KEY:
    raise RuntimeError("GROQ_API_KEY muhit o'zgaruvchisi topilmadi.")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

groq_client = OpenAI(
    api_key=GROQ_API_KEY,
    base_url="https://api.groq.com/openai/v1",
    timeout=20.0,
)


def _generate_text_sync(prompt: str) -> str:
    logger.info("Groq'ga so'rov yuborilyapti...")
    resp = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
    )
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise RuntimeError("Groq bo'sh javob qaytardi.")
    logger.info("Groq'dan javob olindi.")
    return text


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "Assalomu alaykum! Bot ishga tushdi.\n"
        "Savol yoki matn yuboring — javob beraman."
    )


@dp.message(F.voice)
async def handle_voice(message: Message) -> None:
    await message.answer("Hozircha faqat matnli xabarlar qabul qilinadi. Matn yuboring.")


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    msg = await message.answer("Tahlil qilinmoqda...")
    try:
        text = await asyncio.to_thread(_generate_text_sync, message.text)
        await msg.edit_text(text[:4000])
    except Exception as exc:
        logger.exception("Matn xatosi: %s", exc)
        await msg.edit_text(f"Xatolik yuz berdi: {exc}")


async def main() -> None:
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("Polling boshlandi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())