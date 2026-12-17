import logging
import os
import re
import random
import time
from pathlib import Path
from datetime import datetime

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ---------------------------------------------------------------- CONFIG

def env(name, default=None, required=False):
    val = os.environ.get(name, default)
    if required and not val:
        raise SystemExit(f"Missing required env var: {name}")
    return val

BOT_TOKEN = env("BOT_TOKEN", required=True)
CHAT_ID = int(env("CHAT_ID", "0"))
_channel = env("CHANNEL_ID", "")
CHANNEL_ID = int(_channel) if _channel else None

MIN_ACCOUNTS = int(env("MIN_ACCOUNTS", "500"))
MAX_PASSWORD_LENGTH = int(env("MAX_PASSWORD_LENGTH", "10"))
MAX_UPLOAD_MB = int(env("MAX_UPLOAD_MB", "20"))
PART_SIZE = int(env("PART_SIZE", "100000"))

ALLOWED_USERS = {
    int(x) for x in env("ALLOWED_USER_IDS", "").replace(" ", "").split(",") if x
}

TZ = env("TZ")
if TZ:
    os.environ["TZ"] = TZ
    try:
        time.tzset()
    except AttributeError:
        pass

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(env("DATA_DIR", str(BASE_DIR / "data")))
UPLOAD_DIR = DATA_DIR / "received_files"
REPORT_DIR = DATA_DIR / "reports"
for _d in (UPLOAD_DIR, REPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("faketest")

PHONE_RE = re.compile(r"^(?:\+27\d{9}|0\d{9}|\d{9})$")


# ---------------------------------------------------------------- HELPERS

def valid_phone(phone: str) -> bool:
    return bool(PHONE_RE.fullmatch(phone))


def mask_phone(phone: str) -> str:
    return phone[:3] + "*" * max(0, len(phone) - 5) + phone[-2:]


def fake_balance():
    return random.randint(0, 99) / 100, random.randint(0, 99) / 100


def generate_report(phone: str) -> str:
    cash, bonus = fake_balance()
    return (
        "🎯 SIMULATED TEST RESULT\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📱 Phone: {mask_phone(phone)}\n"
        f"💰 Cash: R{cash:.2f}\n"
        f"🎁 Bonus: R{bonus:.2f}\n"
        f"💵 Total: R{cash + bonus:.2f}\n"
        f"⏰ Time: {datetime.now():%Y-%m-%d %H:%M:%S}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⚠️ SIMULATED DATA ONLY\n"
    )


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S_%f")


# ---------------------------------------------------------------- HANDLERS

async def post_init(application: Application):
    if not CHAT_ID:
        log.warning("CHAT_ID not set, skipping startup notification")
        return
    try:
        await application.bot.send_message(
            chat_id=CHAT_ID,
            text=(
                "🟢 BOT ONLINE AGAIN\n\n"
                "FAKETEST CHECKER is running.\n"
                f"⏰ {datetime.now():%Y-%m-%d %H:%M:%S}"
            ),
        )
    except Exception:
        log.exception("Startup notification failed")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "🇿🇦 FAKETEST CHECKER BOT\n\n"
        "Send a TXT file.\n\n"
        f"Minimum entries: {MIN_ACCOUNTS}\n"
        "SA number validation: ON\n"
        "Password filter: ON\n"
        "Simulated balances: ON"
    )


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    await msg.reply_text(
        f"chat_id: {msg.chat_id}\nuser_id: {update.effective_user.id if update.effective_user else 'n/a'}"
    )


async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    document = msg.document

    user = update.effective_user
    if ALLOWED_USERS and (not user or user.id not in ALLOWED_USERS):
        await msg.reply_text("⛔ Not authorised.")
        return

    name = document.file_name or ""
    if not name.lower().endswith(".txt"):
        await msg.reply_text("❌ TXT files only.")
        return

    size = document.file_size or 0
    if size > MAX_UPLOAD_MB * 1024 * 1024:
        await msg.reply_text(f"❌ File too large. Max {MAX_UPLOAD_MB} MB.")
        return

    safe_name = re.sub(r"[^\w.\-]", "_", Path(name).name) or "upload.txt"
    file_path = UPLOAD_DIR / f"{Path(safe_name).stem}_{stamp()}.txt"

    try:
        await msg.chat.send_action(ChatAction.TYPING)

        tg_file = await context.bot.get_file(document.file_id)
        await tg_file.download_to_drive(str(file_path))

        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            lines = [ln.strip() for ln in f if ln.strip()]

        if len(lines) < MIN_ACCOUNTS:
            await msg.reply_text(
                f"❌ Minimum required: {MIN_ACCOUNTS}\nReceived: {len(lines)}"
            )
            return

        valid, skipped = [], 0

        for line in lines:
            if ":" not in line:
                skipped += 1
                continue
            phone, password = (p.strip() for p in line.split(":", 1))
            if not valid_phone(phone):
                skipped += 1
                continue
            if len(password) > MAX_PASSWORD_LENGTH:
                skipped += 1
                continue
            valid.append(phone)

        report_files = []
        base = REPORT_DIR / f"report_{stamp()}"
        for idx in range(0, max(len(valid), 1), PART_SIZE):
            chunk = valid[idx:idx + PART_SIZE]
            if not chunk:
                continue
            path = Path(f"{base}_part{idx // PART_SIZE + 1}.txt")
            with open(path, "w", encoding="utf-8") as rf:
                for phone in chunk:
                    rf.write(generate_report(phone))
                    rf.write("\n")
            report_files.append(path)

        summary = (
            "✅ PROCESSING COMPLETE\n\n"
            f"📊 Total: {len(lines)}\n"
            f"✅ Valid formats: {len(valid)}\n"
            f"❌ Skipped: {skipped}\n\n"
            "💰 Simulated reports generated.\n"
            f"📁 Original saved as: {file_path.name}"
        )

        await msg.reply_text(summary)

        await msg.chat.send_action(ChatAction.UPLOAD_DOCUMENT)
        for path in report_files:
            with open(path, "rb") as f:
                await msg.reply_document(
                    document=f,
                    filename="simulated_reports.txt"
                    if len(report_files) == 1
                    else path.name,
                )

        if CHANNEL_ID:
            try:
                await context.bot.send_message(chat_id=CHANNEL_ID, text=summary)
            except Exception:
                log.exception("Channel post failed")

    except Exception as e:
        log.exception("handle_file failed")
        await msg.reply_text(f"❌ Error: {e}")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    log.error("Unhandled exception", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "❌ Unexpected error. Try again or check the logs."
            )
        except Exception:
            pass


# ---------------------------------------------------------------- MAIN

def main():
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .concurrent_updates(True)
        .build()
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("id", whoami))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_file))
    app.add_error_handler(on_error)

    log.info("FAKETEST BOT RUNNING")
    app.run_polling(drop_pending_updates=True, allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
