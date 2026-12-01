import asyncio
import html
import logging
import os
from pathlib import Path
import re
import tempfile

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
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
BTN_HELP = "ℹ️ Qo‘llanma"

MODE_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text=BTN_TODO), KeyboardButton(text=BTN_FORMALIZER)],
        [KeyboardButton(text=BTN_JUDGE), KeyboardButton(text=BTN_HELP)],
    ],
    resize_keyboard=True,
    input_field_placeholder="Vazifa, matn yoki ovozli xabar yuboring...",
)

user_modes: dict[int, str] = {}
user_granularity: dict[int, int] = {}
last_inputs: dict[int, str] = {}

LANGUAGE_RULE = """
TIL QOIDASI (JUDA MUHIM):
- Agar foydalanuvchi o'zbek tilida yozsa yoki gapirsa, javobni FAQAT toza o'zbek tilida (lotin alifbosida) yoz.
- Qozoqcha (ә, і, ң, ғ, ү, ұ, қ, ө, һ so'z/harf qo'llanmalari yoki qozoqcha grammatika), turkcha yoki boshqa tilga aslo o'tma.
- Agar foydalanuvchi aniq rus yoki ingliz tilida yozsa, o'sha tilda javob ber.
""".strip()

PROMPTS: dict[str, str] = {
    "todo": f"""
{LANGUAGE_RULE}

Sen Goblin.tools uslubidagi Magic ToDo + Estimator yordamchisisan.
Vazifang — foydalanuvchi boshlashga qiynalayotgan ishni darhol bajarish mumkin bo'lgan qadamlarga bo'lish.

Qoidalar:
- Maydalik darajasi (1 dan 5 gacha) berilsa, shunga mos qadamlar tuz (1 = yirik bosqichlar, 5 = juda kichik, oson mikro-qadamlar).
- Har bir qadam aniq harakat bo'lsin va vaqtini oddiy so'z bilan ko'rsat (masalan: taxminan 10 daqiqa).
- Oddiy, toza matn ber: jadval, yulduzcha (*), ortiqcha tire yoki haddan tashqari ko'p maxsus belgilar ishlatma.
- Oxirida umumiy taxminiy vaqtni va darhol boshlash mumkin bo'lgan birinchi qadamni qisqa yoz.
""".strip(),
    "formalizer": f"""
{LANGUAGE_RULE}

Sen Goblin.tools uslubidagi Formalizer yordamchisisan.
Foydalanuvchi yuborgan xom yoki tartibsiz matnni asl ma'nosini saqlagan holda 3 xil ko'rinishda qayta yoz:
1. Rasmiy va professional
2. Muloyim va vazmin
3. Qisqa va aniq

Har bir variantni aniq ajratib ber. Jadval, yulduzcha (*) yoki ortiqcha belgilar ishlatma.
""".strip(),
    "judge": f"""
{LANGUAGE_RULE}

Sen Goblin.tools uslubidagi Judge yordamchisisan.
Foydalanuvchi yuborgan xabar yoki matnning ohangini xolis tahlil qil:
- Qanday ohang yoki kayfiyat sezilayotganini ayt.
- Nima uchun shunday tuyulishini 2-3 qisqa fikr bilan asosla.
- Qanday javob qaytarish ma'qulligini qisqa tavsiya qil.

Oddiy, tushunarli va toza matn yoz. Jadval va yulduzcha (*) ishlatma.
""".strip(),
}

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML),
)
dp = Dispatcher()

groq_client = OpenAI(
    api_key=GROQ_API_KEY,
    base_url="https://api.groq.com/openai/v1",
    timeout=30.0,
)


def _get_mode(user_id: int) -> str:
    return user_modes.get(user_id, "todo")


def _get_granularity(user_id: int) -> int:
    return user_granularity.get(user_id, 3)


def _mode_label(mode: str) -> str:
    return {
        "todo": BTN_TODO,
        "formalizer": BTN_FORMALIZER,
        "judge": BTN_JUDGE,
    }.get(mode, BTN_TODO)


def _clean_telegram_text(text: str) -> str:
    # Barcha '*' va '__' belgilarini olib tashlash
    cleaned = text.replace("*", "").replace("__", "")

    lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            lines.append("")
            continue

        # Markdown jadval ajratuvchi qatorlarni (|---|) tashlab yuborish
        if re.fullmatch(r"[\|\s:\-]+", line):
            continue

        # Jadval satrlarini oddiy matnga o'tkazish
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
            line = ", ".join(cells)

        # "---" chiziqlarini olib tashlash
        if re.fullmatch(r"[-–—=]{3,}", line):
            continue

        # Qator boshidagi "• " yoki "- " ni tozalash
        line = re.sub(r"^\s*[-•]\s+", "", line)

        # Ketma-ket tirelarni vergulga o'tkazish
        line = re.sub(r"\s*[–—]\s*", ", ", line)
        line = re.sub(r"\s+-\s+", ", ", line)

        # Ortiqcha bo'shliqlarni tartiblash
        line = re.sub(r"[ \t]{2,}", " ", line)
        lines.append(line)

    result = "\n".join(lines)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def _build_action_keyboard(mode: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if mode == "todo":
        rows.append(
            [
                InlineKeyboardButton(text="🔄 Qayta tuzish", callback_data="act:regen"),
                InlineKeyboardButton(text="🔬 Yana maydalash", callback_data="act:finer"),
            ]
        )
    elif mode == "formalizer":
        rows.append(
            [
                InlineKeyboardButton(text="🔄 Qayta yozish", callback_data="act:regen"),
            ]
        )
    elif mode == "judge":
        rows.append(
            [
                InlineKeyboardButton(
                    text="✍️ Muloyim javob tayyorlash",
                    callback_data="act:to_formalizer",
                ),
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _format_html_card(mode: str, body_text: str, user_id: int) -> str:
    cleaned_body = _clean_telegram_text(body_text)
    safe_body = html.escape(cleaned_body)
    if mode == "todo":
        level = _get_granularity(user_id)
        header = f"🧩 <b>Magic ToDo + Estimator</b>  <code>Daraja {level}/5</code>"
    elif mode == "formalizer":
        header = "✍️ <b>Formalizer</b>  <code>3 xil ohang</code>"
    else:
        header = "⚖️ <b>Judge</b>  <code>Ohang tahlili</code>"

    return f"{header}\n━━━━━━━━━━━━━━━━━━━━\n\n{safe_body}"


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
    return text


def _process_sync(user_text: str, mode: str, granularity: int) -> str:
    prompt = PROMPTS.get(mode, PROMPTS["todo"])
    payload = (
        f"Maydalik darajasi (1-5): {granularity}\nVazifa: {user_text}"
        if mode == "todo"
        else user_text
    )
    resp = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        temperature=0.3,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": payload},
        ],
    )
    content = (resp.choices[0].message.content or "").strip()
    if not content:
        raise RuntimeError("Groq bo'sh javob qaytardi.")
    return _clean_telegram_text(content)


def _split_chunks(text: str, limit: int = 3900) -> list[str]:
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


async def _send_formatted(
    message: Message,
    status_msg: Message,
    mode: str,
    raw_body: str,
    user_id: int,
    prefix_html: str = "",
) -> None:
    card = _format_html_card(mode, raw_body, user_id)
    full_text = f"{prefix_html}{card}" if prefix_html else card
    chunks = _split_chunks(full_text)
    markup = _build_action_keyboard(mode)

    await status_msg.edit_text(
        chunks[0],
        reply_markup=markup if len(chunks) == 1 else None,
    )
    for idx, part in enumerate(chunks[1:], start=2):
        is_last = idx == len(chunks)
        await message.answer(part, reply_markup=markup if is_last else None)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    user_modes[user_id] = "todo"
    user_granularity.setdefault(user_id, 3)

    text = (
        "<b>Goblin Workspace</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Katta vazifalarni qadamlarga bo‘ling, matn ohangini o‘zgartiring va xabar kayfiyatini tahlil qiling.\n\n"
        f"• <b>{html.escape(BTN_TODO)}</b> — vazifa va taxminiy vaqt\n"
        f"• <b>{html.escape(BTN_FORMALIZER)}</b> — rasmiy, muloyim va qisqa matn\n"
        f"• <b>{html.escape(BTN_JUDGE)}</b> — xabar ohangi va javob tavsiyasi\n\n"
        "<i>Matn yozing yoki ovozli xabar yuboring.</i>"
    )
    await message.answer(text, reply_markup=MODE_KEYBOARD)


@dp.message(F.text == BTN_HELP)
@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    mode = _get_mode(user_id)
    level = _get_granularity(user_id)

    text = (
        "<b>Qo‘llanma</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Faol rejim: <b>{html.escape(_mode_label(mode))}</b>\n"
        f"Maydalik darajasi: <code>{level}/5</code>\n\n"
        "• <b>Ovozli xabar:</b> gapiring, men matnga o‘girib faol rejimda tahlil qilaman.\n"
        "• <b>Tezkor tugmalar:</b> javob ostidagi tugmalar bilan qadamlarni qayta tuzing yoki maydalang."
    )
    await message.answer(text, reply_markup=MODE_KEYBOARD)


@dp.message(F.text.in_({BTN_TODO, BTN_FORMALIZER, BTN_JUDGE}))
async def handle_mode_switch(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    if message.text == BTN_TODO:
        user_modes[user_id] = "todo"
        info = "Qiyin vazifani yozing yoki gapiring — bosqichlarga ajrataman."
    elif message.text == BTN_FORMALIZER:
        user_modes[user_id] = "formalizer"
        info = "Matn yoki ovoz yuboring — rasmiy, muloyim va qisqa variantlarini beraman."
    else:
        user_modes[user_id] = "judge"
        info = "Xabar matnini tashlang — ohangi va niyatini tahlil qilaman."

    await message.answer(
        f"Rejim tanlandi: <b>{html.escape(message.text)}</b>\n<i>{html.escape(info)}</i>",
        reply_markup=MODE_KEYBOARD,
    )


@dp.callback_query(F.data.startswith("act:"))
async def handle_callback_action(callback: CallbackQuery) -> None:
    if not callback.message or not callback.from_user:
        await callback.answer()
        return

    user_id = callback.from_user.id
    action = callback.data.split(":", 1)[1]
    prev_text = last_inputs.get(user_id)

    if action == "to_formalizer":
        user_modes[user_id] = "formalizer"
        await callback.answer("Formalizer rejimi yoqildi")
        await callback.message.answer(
            "Rejim <b>✍️ Formalizer</b> ga o‘tkazildi. Qanday javob yozmoqchi ekaningizni yozing yoki gapiring."
        )
        return

    if not prev_text:
        await callback.answer("Avval matn yoki ovoz yuboring", show_alert=True)
        return

    mode = _get_mode(user_id)
    level = _get_granularity(user_id)
    if action == "finer":
        level = min(5, level + 1)
        user_granularity[user_id] = level
        await callback.answer(f"Maydalik darajasi {level}/5")
    else:
        await callback.answer("Qayta tayyorlanmoqda...")

    status_msg = await callback.message.answer("<i>Yangilanmoqda...</i>")
    try:
        result = await asyncio.to_thread(_process_sync, prev_text, mode, level)
        await _send_formatted(callback.message, status_msg, mode, result, user_id)
    except Exception as exc:
        logger.exception("Callback xatosi: %s", exc)
        await status_msg.edit_text(f"Xatolik: <code>{html.escape(str(exc))}</code>")


@dp.message(F.voice)
async def handle_voice(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    mode = _get_mode(user_id)
    level = _get_granularity(user_id)
    status_msg = await message.answer("🎙 <i>Ovozli xabar o‘qilmoqda...</i>")
    tmp_path: Path | None = None

    try:
        if message.voice.file_size and message.voice.file_size > 24 * 1024 * 1024:
            await status_msg.edit_text("Ovoz fayli hajmi juda katta (maksimal 24 MB).")
            return

        tg_file = await bot.get_file(message.voice.file_id)
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
            tmp_path = Path(tmp.name)

        await bot.download_file(tg_file.file_path, destination=tmp_path)
        transcript = await asyncio.to_thread(_transcribe_voice_sync, str(tmp_path))
        last_inputs[user_id] = transcript

        await status_msg.edit_text(
            f"🧠 <i>{html.escape(_mode_label(mode))} tahlil qilmoqda...</i>"
        )
        result = await asyncio.to_thread(_process_sync, transcript, mode, level)
        prefix = f"🗣 <b>Matn:</b> <i>«{html.escape(transcript)}»</i>\n\n"
        await _send_formatted(message, status_msg, mode, result, user_id, prefix_html=prefix)
    except Exception as exc:
        logger.exception("Ovoz xatosi: %s", exc)
        await status_msg.edit_text(f"Xatolik: <code>{html.escape(str(exc))}</code>")
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else 0
    mode = _get_mode(user_id)
    level = _get_granularity(user_id)
    last_inputs[user_id] = message.text

    status_msg = await message.answer(
        f"🧠 <i>{html.escape(_mode_label(mode))} tahlil qilmoqda...</i>"
    )
    try:
        result = await asyncio.to_thread(_process_sync, message.text, mode, level)
        await _send_formatted(message, status_msg, mode, result, user_id)
    except Exception as exc:
        logger.exception("Matn xatosi: %s", exc)
        await status_msg.edit_text(f"Xatolik: <code>{html.escape(str(exc))}</code>")


async def main() -> None:
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("Bot polling rejimida ishga tushdi.")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())