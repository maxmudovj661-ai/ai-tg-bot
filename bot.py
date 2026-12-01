import asyncio
import logging
import os
from pathlib import Path
import tempfile

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup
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

BTN_TODO = "🧩 Magic ToDo"
BTN_FORMALIZER = "✍️ Formalizer"
BTN_JUDGE = "⚖️ Judge"

MODE_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=BTN_TODO), KeyboardButton(text=BTN_FORMALIZER)],
        [KeyboardButton(text=BTN_JUDGE)],
    ],
    resize_keyboard=True,
)

# Foydalanuvchi bo'yicha joriy rejim (standart: Magic ToDo + Estimator)
user_modes: dict[int, str] = {}

PROMPTS: dict[str, str] = {
    "todo": """
Sen Goblin.tools uslubidagi «Magic ToDo + Estimator» yordamchisisan.
Foydalanuvchi katta, murakkab yoki boshlash qiyin bo'lgan vazifani yuboradi.

Vazifalaring:
1. Foydalanuvchi qaysi tilda yozsa (ko'pincha o'zbek yoki rus tilida), javobni o'sha tilda ber.
2. Vazifani darhol boshlash oson bo'lgan 5–8 ta mayda, aniq harakat qadamlariga bo'l (har bir qadam 5–20 daqiqalik bo'lsin).
3. Har bir qadam yonida taxminiy vaqtni ko'rsat (masalan: `~10 daq`).
4. Oxirida umumiy taxminiy vaqtni hisobla va birinchi qadamni hoziroq boshlash uchun qisqa turtki ber.

Javob formati:
🧩 **Qadamlar va vaqt taxmini (Magic ToDo + Estimator)**
- [ ] (1-qadam) — `~10 daq`
- [ ] (2-qadam) — `~15 daq`
...

⏱ **Taxminiy jami vaqt:** ~XX daqiqa
🚀 **Birinchi qadam:** (Eng oson boshlanish nuqtasi)
""".strip(),
    "formalizer": """
Sen Goblin.tools uslubidagi «Formalizer» yordamchisisan.
Foydalanuvchi xom, hissiyotli, tartibsiz yoki juda qisqa matn yuboradi.

Vazifalaring:
1. Foydalanuvchi qaysi tilda yozsa, javobni o'sha tilda ber.
2. Asl ma'noni o'zgartirmasdan, matnni 3 ta foydali variantga keltir:
   - **Rasmiy va aniq** (ish, rahbariyat, universitet yoki rasmiy murojaat uchun)
   - **Muloyim va yumshoq** (do'stona, konfliktsiz va ehtiyotkor ohang)
   - **Qisqa va lo'nda** (tez o'qiladigan, ortiqcha so'zlarsiz)

Javob formati:
🏛 **Rasmiy:**
(matn)

🤝 **Muloyim:**
(matn)

⚡ **Qisqa:**
(matn)
""".strip(),
    "judge": """
Sen Goblin.tools uslubidagi «Judge» yordamchisisan.
Foydalanuvchi biror xabar, yozishma yoki matnni tashlab, uning ohangini va niyatini tushunmoqchi bo'ladi.

Vazifalaring:
1. Foydalanuvchi qaysi tilda yozsa, javobni o'sha tilda, xolis va xotirjam ohangda ber.
2. Matndagi asosiy ohangni (masalan: neytral, rasmiy, shoshilinch, sovuq, kinoyali, norozi yoki samimiy) aniqla.
3. Nima uchun shunday tuyulishini 2–3 qisqa nuqtada asosla va foydalanuvchiga qanday javob qaytarish bo'yicha qisqa maslahat ber.

Javob formati:
⚖️ **Aniqlangan ohang:** (ohang nomi)
🔍 **Nima uchun shunday?**
- (1-dalil)
- (2-dalil)
💬 **Javob berish bo'yicha maslahat:** (qisqa tavsiya)
""".strip(),
}

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

groq_client = OpenAI(
    api_key=GROQ_API_KEY,
    base_url="https://api.groq.com/openai/v1",
    timeout=30.0,
)


def _get_user_mode(user_id: int | None) -> str:
    if user_id is None:
        return "todo"
    return user_modes.get(user_id, "todo")


def _mode_title(mode: str) -> str:
    mapping = {
        "todo": BTN_TODO,
        "formalizer": BTN_FORMALIZER,
        "judge": BTN_JUDGE,
    }
    return mapping.get(mode, BTN_TODO)


def _transcribe_voice_sync(file_path: str) -> str:
    logger.info("Groq Whisper orqali ovoz matnga aylantirilmoqda...")
    with open(file_path, "rb") as audio_file:
        transcript = groq_client.audio.transcriptions.create(
            model="whisper-large-v3-turbo",
            file=audio_file,
        )
    text = (transcript.text or "").strip()
    if not text:
        raise RuntimeError("Ovozdan matn ajratib bo'lmadi.")
    logger.info("Ovoz matnga aylantirildi.")
    return text


def _process_with_mode_sync(user_text: str, mode: str) -> str:
    system_prompt = PROMPTS.get(mode, PROMPTS["todo"])
    logger.info("Groq'ga so'rov yuborilyapti (rejim=%s)...", mode)
    resp = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        temperature=0.35,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
    )
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise RuntimeError("Groq bo'sh javob qaytardi.")
    logger.info("Groq'dan javob olindi (rejim=%s).", mode)
    return text


def _split_message(text: str, limit: int = 4000) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > limit:
            if current:
                chunks.append(current.strip())
                current = ""
            while len(line) > limit:
                chunks.append(line[:limit])
                line = line[limit:]
        current += line
    if current.strip():
        chunks.append(current.strip())
    return chunks


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    user_modes[user_id] = "todo"
    await message.answer(
        "Assalomu alaykum! Bot **Goblin.tools** uslubida ishga tushdi.\n\n"
        "Pastdagi tugmalar orqali rejimni tanlang:\n"
        f"• **{BTN_TODO}** — katta ishni mayda qadamlarga bo‘lib, vaqtini hisoblaydi\n"
        f"• **{BTN_FORMALIZER}** — matnni rasmiy, muloyim yoki qisqa ko‘rinishga keltiradi\n"
        f"• **{BTN_JUDGE}** — xabar ohangini aniqlab, javob taklif qiladi\n\n"
        "Matn yoki ovozli xabar yuboring. Rejimlarni ko‘rish uchun `/mode` buyrug‘ini bosing.",
        reply_markup=MODE_KEYBOARD,
    )


@dp.message(Command("mode"))
async def cmd_mode(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None
    current = _mode_title(_get_user_mode(user_id))
    await message.answer(
        f"Hozirgi faol rejim: **{current}**\n"
        "Kerakli rejimni tugmadan tanlang:",
        reply_markup=MODE_KEYBOARD,
    )


@dp.message(F.text.in_({BTN_TODO, BTN_FORMALIZER, BTN_JUDGE}))
async def handle_mode_button(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if message.text == BTN_TODO:
        user_modes[user_id] = "todo"
        desc = "Katta vazifani yozing yoki gapiring — mayda qadamlar va vaqt taxminini chiqaraman."
    elif message.text == BTN_FORMALIZER:
        user_modes[user_id] = "formalizer"
        desc = "Matn yoki ovoz yuboring — rasmiy, muloyim va qisqa variantlarini tayyorlayman."
    else:
        user_modes[user_id] = "judge"
        desc = "Xabar yoki matn yuboring — uning ohangi va niyatini tahlil qilib beraman."

    await message.answer(
        f"Rejim o‘zgartirildi: **{message.text}**\n{desc}",
        reply_markup=MODE_KEYBOARD,
    )


@dp.message(F.voice)
async def handle_voice(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None
    mode = _get_user_mode(user_id)
    status_msg = await message.answer("🎙 Ovozli xabar matnga aylantirilmoqda...")
    tmp_path: Path | None = None
    try:
        if message.voice.file_size and message.voice.file_size > 24 * 1024 * 1024:
            await status_msg.edit_text("Ovozli xabar hajmi juda katta (maksimal 24 MB).")
            return

        tg_file = await bot.get_file(message.voice.file_id)
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            tmp_path = Path(tmp.name)

        await bot.download_file(tg_file.file_path, destination=tmp_path)

        transcribed_text = await asyncio.to_thread(_transcribe_voice_sync, str(tmp_path))
        await status_msg.edit_text(f"📝 Matn olindi ({_mode_title(mode)} tahlil qilmoqda)...")

        processed = await asyncio.to_thread(_process_with_mode_sync, transcribed_text, mode)
        final_output = f"🗣 **Eshitilgan matn:**\n_{transcribed_text}_\n\n{processed}"

        chunks = _split_message(final_output)
        await status_msg.edit_text(chunks[0])
        for part in chunks[1:]:
            await message.answer(part)
    except Exception as exc:
        logger.exception("Ovozni qayta ishlashda xato: %s", exc)
        await status_msg.edit_text(f"Ovozni qayta ishlashda xato yuz berdi: {exc}")
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None
    mode = _get_user_mode(user_id)
    status_msg = await message.answer(f"{_mode_title(mode)} ishlamoqda...")
    try:
        result = await asyncio.to_thread(_process_with_mode_sync, message.text, mode)
        chunks = _split_message(result)
        await status_msg.edit_text(chunks[0])
        for part in chunks[1:]:
            await message.answer(part)
    except Exception as exc:
        logger.exception("Matnni qayta ishlashda xato: %s", exc)
        await status_msg.edit_text(f"Xatolik yuz berdi: {exc}")


async def main() -> None:
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("Polling boshlandi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())