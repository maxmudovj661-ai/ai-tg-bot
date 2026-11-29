import os
import asyncio
import logging
from aiohttp import web
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F
from aiogram.types import Message
from aiogram.filters import CommandStart
from google import genai

load_dotenv()
logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

gemini_client = genai.Client(api_key=GEMINI_API_KEY)

SYSTEM_PROMPT = """
Sen foydalanuvchining tartibsiz fikrlari, ovozli eslatmalari va matnlarini tahlil qilib, 
ularni aniq tuzilmaga soluvchi shaxsiy AI-yordamchisan.

Ovozli xabarni tinglab yoki matnni o'qib, o'zbek tilida tahlil qil va quyidagi bo'limlarga ajrat (faqat mavjud bo'lganlarini yoz):

📌 Asosiy mazmun: (1-2 gapda qisqa xulosa)
✅ Bajariladigan ishlar (Vazifalar): (Ro'yxat ko'rinishida, agar vaqti aytilgan bo'lsa yoniga yoz)
💡 G'oyalar va fikrlar: (Yangi g'oyalar bo'lsa)
💰 Xarajatlar / Moliyaviy eslatmalar: (Pul yoki xarid haqida gap bo'lsa)

Javobni qisqa, tushunarli va tartibli qilib qaytar. Yulduzcha (*) yoki pastki chiziq (_) kabi maxsus belgilarni ortiqcha ishlatma.
"""


async def generate(contents, timeout):
    last = None
    for attempt in range(4):
        try:
            return await asyncio.wait_for(
                gemini_client.aio.models.generate_content(
                    model="gemini-3.8-flash", contents=contents
                ),
                timeout=timeout,
            )
        except Exception as e:
            last = e
            if "503" in str(e) or "UNAVAILABLE" in str(e) or "429" in str(e):
                logging.warning("Gemini busy (attempt %d): %s", attempt + 1, e)
                await asyncio.sleep(2 * (attempt + 1))
                continue
            raise
    raise last


async def send_formatted_reply(msg: Message, text: str):
    cleaned = (text or "").strip()
    if not cleaned:
        cleaned = "Bo‘sh javob qaytdi."
    try:
        await msg.edit_text(cleaned, parse_mode="Markdown")
    except Exception:
        await msg.edit_text(cleaned)


@dp.message(CommandStart())
async def start_handler(message: Message):
    await message.answer(
        "Assalomu alaykum! Menga istalgan ovozli xabar yuboring yoki tartibsiz fikrlaringizni yozing.\n"
        "Men ularni tahlil qilib, vazifalar va g‘oyalarga ajratib beraman."
    )


@dp.message(F.voice)
async def voice_handler(message: Message):
    wait_msg = await message.answer("🎙 Ovozli xabar tinglanmoqda va tahlil qilinmoqda...")
    file_path = f"voice_{message.from_user.id}_{message.message_id}.ogg"

    try:
        file = await bot.get_file(message.voice.file_id)
        await bot.download_file(file.file_path, file_path)

        uploaded_audio = await gemini_client.aio.files.upload(file=file_path)

        response = await generate([SYSTEM_PROMPT, uploaded_audio], 90)

        await gemini_client.aio.files.delete(name=uploaded_audio.name)

        await send_formatted_reply(wait_msg, response.text)

    except Exception as e:
        logging.exception("Handler failed")
        await send_formatted_reply(wait_msg, f"Xatolik yuz berdi: {e}")
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)


@dp.message(F.text)
async def text_handler(message: Message):
    wait_msg = await message.answer("⏳ Tahlil qilinmoqda...")
    try:
        response = await generate(f"{SYSTEM_PROMPT}\n\nFoydalanuvchi matni:\n{message.text}", 60)
        await send_formatted_reply(wait_msg, response.text)
    except Exception as e:
        logging.exception("Handler failed")
        await send_formatted_reply(wait_msg, f"Xatolik yuz berdi: {e}")


async def start_health_server() -> web.AppRunner:
    async def health(request: web.Request) -> web.Response:
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()

    port = int(os.getenv("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    return runner


async def main():
    runner = await start_health_server()
    print("Bot ishga tushdi...")
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())