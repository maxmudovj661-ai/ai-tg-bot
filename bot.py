import asyncio
import logging
import os

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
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

SYSTEM_PROMPT = """
Sen «Ma'lumot ko'pligi va vaqt yetishmasligi» (Information Overload) muammosini hal qiluvchi shaxsiy AI yordamchisan.
Foydalanuvchi senga kun davomidagi tartibsiz fikrlarini, uzun matnlarini, eslatmalarini yoki xabarlarini yuboradi.

Vazifalaring:
1. Foydalanuvchi qaysi tilda (ko'pincha o'zbek yoki rus tilida) yozsa, javobni o'sha tilda va tabiiy, tushunarli uslubda ber.
2. Matndagi yozuv/imlo va tartibsizliklarni to'g'rilab, ma'nosini buzmasdan ixchamlashtir.
3. Javobni doimo quyidagi aniq tuzilmada taqdim et (agar biror bo'limga oid ma'lumot bo'lmasa, «— Ma'lumot yo'q» deb yoz):

📌 **Qisqa xulosa**
- (Asosiy mazmun 1–3 ta qisqa jumlada)

✅ **Bugun qilinadigan ishlar (Action Items)**
- [ ] (Bajarilishi kerak bo'lgan aniq vazifalar, muddat yoki mas'ul bo'lsa ko'rsat)

💡 **G‘oyalar**
- (Yangi fikrlar, loyiha yoki takliflar)

💸 **Xarajatlar**
- (Tilga olingan xarajatlar, summalar yoki to'lovlar)

🗂 **Boshqa muhim eslatmalar**
- (Sana, uchrashuv, manzil yoki saqlab qo'yish kerak bo'lgan faktlar)

Qoidalar:
- O'zingdan yolg'on fakt yoki bo'lmagan vazifa qo'shma.
- Foydalanuvchi shunchaki savol bersa yoki suhbatlashsa, avval savolga aniq javob ber, keyin kerak bo'lsa tegishli vazifa/g'oyani qisqa qayd et.
- Javobni lo'nda, strukturalangan va tez o'qiladigan qilib yoz.
""".strip()

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

groq_client = OpenAI(
    api_key=GROQ_API_KEY,
    base_url="https://api.groq.com/openai/v1",
    timeout=25.0,
)


def _organize_text_sync(user_text: str) -> str:
    logger.info("Groq'ga tartiblash so'rovi yuborilyapti...")
    resp = groq_client.chat.completions.create(
        model="openai/gpt-oss-120b",
        temperature=0.3,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_text},
        ],
    )
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise RuntimeError("Groq bo'sh javob qaytardi.")
    logger.info("Groq'dan tartiblangan javob olindi.")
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
    await message.answer(
        "Assalomu alaykum! Men sizning **Information Overload** yordamchingizman.\n\n"
        "Kun davomidagi tartibsiz fikrlaringizni, vazifalaringizni, g‘oyalaringizni yoki "
        "xarajatlaringizni bitta xabarda yuboring — men ularni tartiblab:\n"
        "• **Qisqa xulosa**\n"
        "• **Bugun qilinadigan ishlar**\n"
        "• **G‘oyalar**\n"
        "• **Xarajatlar**\n"
        "bo‘limlariga ajratib beraman.\n\n"
        "Yordam uchun `/help` buyrug‘ini yuboring."
    )


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "**Qanday foydalanish mumkin?**\n"
        "Tartibsiz matn yozib yuboring, masalan:\n"
        "«Bugun kechqurun soat 19:00 da hisobotni topshirish kerak, tushlikka 45 ming so'm ketdi, "
        "keyin telegram botga ovozli eslatma qo'shish g'oyasi keldi».\n\n"
        "Men xatolarni to‘g‘rilab, barchasini bo‘limlarga bo‘lib beraman.\n"
        "*(Eslatma: ovozli xabarlar funksiyasi hozircha vaqtincha o‘chirilgan, matn yuboring.)*"
    )


@dp.message(F.voice)
async def handle_voice(message: Message) -> None:
    await message.answer(
        "Ovozli xabarlarni qayta ishlash hozircha vaqtincha o‘chirilgan. "
        "Iltimos, fikrlaringizni matn ko‘rinishida yuboring."
    )


@dp.message(F.text)
async def handle_text(message: Message) -> None:
    status_msg = await message.answer("Ma'lumotlar tartiblanmoqda...")
    try:
        result = await asyncio.to_thread(_organize_text_sync, message.text)
        chunks = _split_message(result)
        await status_msg.edit_text(chunks[0])
        for part in chunks[1:]:
            await message.answer(part)
    except Exception as exc:
        logger.exception("Matnni tartiblashda xato: %s", exc)
        await status_msg.edit_text(f"Xatolik yuz berdi: {exc}")


async def main() -> None:
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("Polling boshlandi...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())