import asyncio
import logging
import os
from pathlib import Path
import tempfile
import time

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN topilmadi.")
if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY topilmadi.")

MODELS = ["gemini-2.5-flash", "gemini-2.0-flash"]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
gemini_client = genai.Client(
    api_key=GEMINI_API_KEY,
    http_options=types.HttpOptions(timeout=20000),
)


def _is_retryable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(code in msg for code in ("503", "500", "429", "unavailable", "overloaded", "resource_exhausted"))


def _call_with_retry(contents: object) -> str:
    last_exc: Exception | None = None

    for model_name in MODELS:
        for attempt in range(1, 4):  # har modelga 3 martagacha urinish
            try:
                logger.info("Model=%s, urinish=%s so'rov yuborilyapti...", model_name, attempt)
                resp = gemini_client.models.generate_content(
                    model=model_name,
                    contents=contents,
                )
                text = (resp.text or "").strip()
                if text:
                    return text
            except Exception as exc:
                last_exc = exc
                logger.warning("Model=%s, urinish=%s xato: %s", model_name, attempt, exc)
                if _is_retryable_error(exc):
                    sleep_sec = attempt * 1.5
                    time.sleep(sleep_sec)
                else:
                    break  # boshqa turdagi xato bo'lsa, keyingi modelga o'tamiz

    if last_exc:
        raise last_exc
    return "Bo'sh javob qaytdi."


def _generate_text_sync(prompt: str) -> str:
    return _call_with_retry(prompt)


def _analyze_voice_sync(file_path: str, prompt: str) -> str:
    uploaded = gemini_client.files.upload(file=file_path)
    try:
        return _call_with_retry([uploaded, prompt])
    finally:
        try:
            gemini_client.files.delete(name=uploaded.name)
        except Exception as exc:
            logger.warning("Faylni o'chirishda xato: %s", exc)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer("Bot tayyor! Matn yoki ovozli xabar yuboring.")


@dp.message(F.voice)
async def handle_voice(message: Message) -> None:
    msg = await message.answer("Ovoz tahlil qilinyapti...")
    tmp_path: Path | None = None
    try:
        tg_file = await bot.get_file(message.voice.file_id)
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        await bot.download_file(tg_file.file_path, destination=tmp_path)

        prompt = "Ushbu ovozli xabarni qisqa va aniq tahlil qilib yozib ber."
        text = await asyncio.to_thread(_analyze_voice_sync, str(tmp_path), prompt)
        await msg.edit_text(text[:4000])
    except Exception as exc:
        logger.exception("Ovoz xatosi: %s", exc)
        await msg.edit_text("Gemini serverlari hozir band (503). Bir ozdan keyin yana urinib ko'ring.")
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    msg = await message.answer("Tahlil qilinmoqda...")
    try:
        text = await asyncio.to_thread(_generate_text_sync, message.text)
        await msg.edit_text(text[:4000])
    except Exception as exc:
        logger.exception("Matn xatosi: %s", exc)
        await msg.edit_text("Gemini serverlari hozir band (503). Bir ozdan keyin yana urinib ko'ring.")


async def main() -> None:
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("Polling boshlandi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())