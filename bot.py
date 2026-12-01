import asyncio
import logging
import os
from pathlib import Path
import re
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

user_modes: dict[int, str] = {}

PROMPTS: dict[str, str] = {
    "todo": """
Sen Goblin.tools uslubidagi amaliy rejalashtirish va vaqt baholash (Magic ToDo + Estimator) mutaxassisisisan.
Vazifang — odam boshlashga qiynalayotgan ishni darhol boshlab ketish mumkin bo'lgan kichik, aniq qadamlarga bo'lish.

Qoidalar:
- Foydalanuvchi qaysi tilda yozsa, o'sha tilda tabiiy va aniq yoz.
- Javobni oddiy matn va raqamlangan ro'yxat (1., 2., 3...) ko'rinishida ber. Jadval chizma.
- Har bir qadam 5–25 daqiqalik aniq harakat bo'lsin va vaqtini oddiy so'z bilan yoz (masalan: taxminan 10 daqiqa).
- Oxirida umumiy taxminiy vaqtni va hozir boshlash mumkin bo'lgan birinchi qadamni ayt.
""".strip(),
    "formalizer": """
Sen Goblin.tools uslubidagi matn tahriri va muloqot uslubi (Formalizer) mutaxassisisisan.
Foydalanuvchi yuborgan xom yoki tartibsiz matnni asl ma'nosini saqlagan holda 3 xil ko'rinishda qayta yoz:
1. Rasmiy va professional
2. Muloyim va yumshoq
3. Qisqa va aniq

Javobni oddiy matn ko'rinishida ber, jadval yoki ortiqcha belgilar ishlatma. Foydalanuvchi tilida yoz.
""".strip(),
    "judge": """
Sen Goblin.tools uslubidagi muloqot va ohang tahlilchisi (Judge) mutaxassisisisan.
Yuborilgan xabar yoki matnning ohangini xolis tahlil qil: qanday kayfiyat yoki niyat sezilayotganini, nima uchun shunday tuyulishini va qanday javob qaytarish ma'qulligini tushunarli tilda yoz.
Jadval yoki ortiqcha bezak ishlatma. Foydalanuvchi tilida yoz.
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


def _clean_telegram_text(text: str) -> str:
    # Markdown ** va __ belgilarini olib tashlash
    cleaned = text.replace("**", "").replace("__", "")

    lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue

        # Markdown jadval ajratuvchi qatorlarni (|---|) tashlab yuborish
        if re.fullmatch(r"[\|\s:\-]+", line):
            continue

        # Jadval satrlarini (| ustun | ustun |) oddiy matnga o'tkazish
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
            line = " — ".join(cells)

        # "---" chiziqlarini olib tashlash
        if re.fullmatch(r"[-–—=]{3,}", line):
            continue

        # Qator boshidagi "- " yoki "* " o'rniga toza vergul/nuqta emas, oddiy bo'shliq/matn
        line = re.sub(r"^\s*[-*•]\s+", "", line)

        # Ketma-ket tire va en-dash/em-dashlarni ixchamlashtirish
        line = re.sub(r"\s*[–—]\s*", ", ", line)
        line = re.sub(r"\s+-\s+", ", ", line)

        # Ortiqcha bo'shliqlarni tartiblash
        line = re.sub(r"[ \t]{2,}", " ", line)
        lines.append(line)

    result = "\n".join(lines)
    # 3 tadan ortiq ketma-ket bo'sh qatorni 2 taga tushirish
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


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
        temperature=0.45,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
    )
    raw_text = (resp.choices[0].message.content or "").strip()
    if not raw_text:
        raise RuntimeError("Groq bo'sh javob qaytardi.")
    cleaned = _clean_telegram_text(raw_text)
    logger.info("Groq'dan javob olindi va tozalandi (rejim=%s).", mode)
    return cleaned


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
        "Assalomu alaykum! Bot Goblin.tools uslubida ishga tushdi.\n\n"
        "Pastdagi tugmalar orqali kerakli rejimni tanlang:\n"
        f"• {BTN_TODO} — katta vazifani aniq qadamlarga bo‘lib, vaqtini hisoblaydi\n"
        f"• {BTN_FORMALIZER} — matnni rasmiy, muloyim yoki qisqa ko‘rinishga keltiradi\n"
        f"• {BTN_JUDGE} — xabar ohangini tahlil qilib, javob maslahatini beradi\n\n"
        "Matn yoki ovozli xabar yuboring. Rejimni ko‘rish uchun /mode buyrug‘idan foydalaning.",
        reply_markup=MODE_KEYBOARD,
    )


@dp.message(Command("mode"))
async def cmd_mode(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None
    current = _mode_title(_get_user_mode(user_id))
    await message.answer(
        f"Hozirgi rejim: {current}\nKerakli rejimni tugmadan tanlang:",
        reply_markup=MODE_KEYBOARD,
    )


@dp.message(F.text.in_({BTN_TODO, BTN_FORMALIZER, BTN_JUDGE}))
async def handle_mode_button(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if message.text == BTN_TODO:
        user_modes[user_id] = "todo"
        desc = "Vazifani yozing yoki gapiring — uni aniq qadamlar va vaqt taxminiga ajrataman."
    elif message.text == BTN_FORMALIZER:
        user_modes[user_id] = "formalizer"
        desc = "Matn yoki ovoz yuboring — rasmiy, muloyim va qisqa variantlarini tayyorlayman."
    else:
        user_modes[user_id] = "judge"
        desc = "Xabar yuboring — uning ohangi va niyatini xolis tahlil qilib beraman."

    await message.answer(
        f"Rejim tanlandi: {message.text}\n{desc}",
        reply_markup=MODE_KEYBOARD,
    )


@dp.message(F.voice)
async def handle_voice(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None
    mode = _get_user_mode(user_id)
    status_msg = await message.answer("Ovozli xabar matnga aylantirilmoqda...")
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
        await status_msg.edit_text(f"Matn olindi, {_mode_title(mode)} tahlil qilmoqda...")

        processed = await asyncio.to_thread(_process_with_mode_sync, transcribed_text, mode)
        final_output = f"Eshitilgan matn:\n«{transcribed_text}»\n\n{processed}"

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
    status_msg = await message.answer(f"{_mode_title(mode)} tahlil qilmoqda...")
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