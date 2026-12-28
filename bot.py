"""Telegram bot that encodes videos to HEVC (x265).

Runs as a webhook service (Render) or with long polling (local use).
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import tempfile
from pathlib import Path

from aiohttp import web
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from encoder import EncodeError, encode_video

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("encoder-bot")

TOKEN = os.environ.get("BOT_TOKEN", "").strip()
WEBHOOK_PATH = "/telegram"
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").strip() or None
POLLING = os.environ.get("POLLING", "").strip().lower() in {"1", "true", "yes"}

CRF = int(os.environ.get("CRF", "28"))
PRESET = os.environ.get("PRESET", "medium")
MAX_JOBS = max(1, int(os.environ.get("MAX_JOBS", "1")))
MAX_INPUT_MB = int(os.environ.get("MAX_INPUT_MB", "20"))
MAX_OUTPUT_MB = int(os.environ.get("MAX_OUTPUT_MB", "50"))
ENCODE_TIMEOUT = int(os.environ.get("ENCODE_TIMEOUT_SECONDS", "1800"))

VIDEO_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".webm",
    ".m4v",
    ".ts",
    ".flv",
    ".wmv",
    ".mpg",
    ".mpeg",
    ".3gp",
}

HELP_TEXT = (
    "Send me a video file and I encode it to HEVC (H.265) MP4.\n\n"
    f"Limits: {MAX_INPUT_MB} MB in, {MAX_OUTPUT_MB} MB out, "
    "one file at a time.\n"
    "The file comes back in this chat."
)

# One semaphore controls how many ffmpeg jobs run at the same time.
_encode_slots: asyncio.Semaphore


def _is_video(message) -> bool:
    if message.video is not None:
        return True
    document = message.document
    if document is None:
        return False
    suffix = Path(document.file_name or "").suffix.lower()
    return suffix in VIDEO_EXTENSIONS


async def _post_init(application: Application) -> None:
    global _encode_slots
    _encode_slots = asyncio.Semaphore(MAX_JOBS)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(HELP_TEXT)


async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if message is None:
        return

    if not _is_video(message):
        await message.reply_text(
            "I only encode video files. Send an MP4, MKV, MOV or similar."
        )
        return

    media = message.video or message.document
    size = media.file_size or 0
    if size > MAX_INPUT_MB * 1024 * 1024:
        await message.reply_text(
            f"That file is {size / (1024 * 1024):.0f} MB. "
            f"I can take files up to {MAX_INPUT_MB} MB."
        )
        return

    status = await message.reply_text("Got the file. Waiting for a free encoder.")
    workdir = Path(tempfile.mkdtemp(prefix="encode-"))
    src = workdir / "input"
    dst = workdir / "output.mp4"

    try:
        telegram_file = await media.get_file()
        await telegram_file.download_to_drive(custom_path=src)

        async with _encode_slots:
            await status.edit_text(
                f"Encoding to HEVC at CRF {CRF}. This can take a few minutes."
            )
            await encode_video(
                src,
                dst,
                crf=CRF,
                preset=PRESET,
                timeout=ENCODE_TIMEOUT,
            )

        out_bytes = dst.stat().st_size
        if out_bytes > MAX_OUTPUT_MB * 1024 * 1024:
            await status.edit_text(
                f"Encoding worked, but the result is "
                f"{out_bytes / (1024 * 1024):.0f} MB. Telegram bots can send "
                f"at most {MAX_OUTPUT_MB} MB. Try a shorter video or a "
                "higher CRF."
            )
            return

        before_mb = size / (1024 * 1024)
        after_mb = out_bytes / (1024 * 1024)
        with dst.open("rb") as video:
            await message.reply_video(
                video=video,
                filename="encoded.mp4",
                supports_streaming=True,
                caption=(
                    f"HEVC (x265), CRF {CRF}, preset {PRESET}. "
                    f"{before_mb:.1f} MB to {after_mb:.1f} MB."
                ),
            )
        try:
            await status.delete()
        except Exception:
            log.debug("could not delete the status message")
    except EncodeError as exc:
        log.warning("encode failed: %s", exc)
        await status.edit_text(f"Encoding failed: {exc}")
    except Exception:
        log.exception("job failed")
        await status.edit_text("Something broke while encoding. Please try again.")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def register_handlers(application: Application) -> None:
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", start))
    application.add_handler(MessageHandler(filters.UpdateType.MESSAGE & ~filters.COMMAND, handle_media))


def _build_application(use_updater: bool) -> Application:
    builder = Application.builder().token(TOKEN).concurrent_updates(8).post_init(_post_init)
    if not use_updater:
        builder = builder.updater(None)
    application = builder.build()
    register_handlers(application)
    return application


async def run_webhook(application: Application) -> None:
    base = (
        os.environ.get("WEBHOOK_BASE_URL", "").strip()
        or os.environ.get("RENDER_EXTERNAL_URL", "").strip()
    )
    if not base:
        raise SystemExit(
            "Set WEBHOOK_BASE_URL to your public https URL, "
            "or set POLLING=1 to run locally."
        )
    if not base.startswith("http"):
        base = f"https://{base}"
    public_url = f"{base.rstrip('/')}{WEBHOOK_PATH}"

    async def telegram(request: web.Request) -> web.Response:
        if (
            WEBHOOK_SECRET
            and request.headers.get("X-Telegram-Bot-Api-Secret-Token")
            != WEBHOOK_SECRET
        ):
            raise web.HTTPForbidden()
        update = Update.de_json(await request.json(), application.bot)
        await application.update_queue.put(update)
        return web.Response(status=200)

    async def healthz(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    web_app = web.Application()
    web_app.router.add_post(WEBHOOK_PATH, telegram)
    web_app.router.add_get("/healthz", healthz)
    web_app.router.add_get("/", healthz)

    runner = web.AppRunner(web_app)
    await runner.setup()
    port = int(os.environ.get("PORT", "8080"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    log.info("listening on 0.0.0.0:%s", port)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass

    try:
        async with application:
            await application.start()
            await application.bot.set_webhook(
                url=public_url,
                secret_token=WEBHOOK_SECRET,
                allowed_updates=Update.ALL_TYPES,
                drop_pending_updates=True,
            )
            log.info("webhook set to %s", public_url)
            await stop.wait()
            log.info("shutdown signal received")
            await application.stop()
    finally:
        await runner.cleanup()


def main() -> None:
    if not TOKEN:
        raise SystemExit("Set BOT_TOKEN to the token from @BotFather.")

    if POLLING:
        log.info("starting in polling mode")
        _build_application(use_updater=True).run_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=True,
        )
        return

    asyncio.run(run_webhook(_build_application(use_updater=False)))


if __name__ == "__main__":
    main()
