# Encoder Bot

A Telegram bot that converts a video to HEVC (H.265) MP4 with ffmpeg.
It runs as a webhook service on Render.

## What it does

- You send a video file. The bot encodes it to HEVC MP4.
- The bot sends the new file back in the chat.
- It shows the file size before and after the encode.

## Limits to know first

- The Telegram Bot API lets a bot download files up to 20 MB only.
- The same API lets a bot send files up to 50 MB only.
- A Render free service sleeps after about 15 minutes without traffic.
  The first message after sleep is slow. A paid service stays awake.
- ffmpeg uses much CPU. Free Render instances are small, so one job at a
  time is the default (`MAX_JOBS=1`).

## Files

| File | Purpose |
| --- | --- |
| `bot.py` | Telegram handlers and the webhook server |
| `encoder.py` | The ffmpeg command |
| `Dockerfile` | Python 3.12 plus ffmpeg with libx265 |
| `render.yaml` | Render Blueprint |
| `.env.example` | Environment variables for local use |

## Step 1: Make the bot token

1. Open Telegram and start a chat with `@BotFather`.
2. Send `/newbot` and follow the steps.
3. Copy the token. It looks like `123456789:AAH...`.

Keep the token private. Do not put it in the repo.

## Step 2: Deploy on Render

The repo is at
[github.com/AnimeSparta/telegram-hevc-encoder-bot](https://github.com/AnimeSparta/telegram-hevc-encoder-bot).

1. Sign in to [Render](https://render.com).
2. Click **New > Blueprint**.
3. Select `AnimeSparta/telegram-hevc-encoder-bot`.
   If the repo is not in the list, click **Configure account** on GitHub
   and give Render access to this repo only.
4. Render reads `render.yaml` and shows one service, `encoder-bot`.
5. Find the `BOT_TOKEN` row. Paste the token from Step 1 in the value box.
   `render.yaml` marks `BOT_TOKEN` with `sync: false`, so Render asks for
   the value and never stores it in the repo.
   Do not edit `render.yaml` to add the token.
6. Click **Apply**. Render builds the Docker image and starts the service.
7. Wait for the log line `webhook set to https://.../telegram`.

Render sets `RENDER_EXTERNAL_URL` itself. The bot uses it as the webhook
URL. Render also generates `WEBHOOK_SECRET`.

### Change the token later

1. Open the Render dashboard.
2. Open the `encoder-bot` service.
3. Click **Environment**.
4. Edit `BOT_TOKEN` and save.
5. The service restarts and sets the webhook again.

You can also deploy by hand: **New > Web Service**, choose the repo,
runtime **Docker**, health check path `/healthz`, then add the env vars.

## Step 3: Talk to the bot

Open the bot in Telegram. Send `/start`. Send a video under 20 MB.

## Run locally

Polling mode needs no public URL:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
# ffmpeg must be on PATH: apt-get install ffmpeg
BOT_TOKEN=xxx POLLING=1 python bot.py
```

Webhook mode locally needs a public URL in `WEBHOOK_BASE_URL`.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `BOT_TOKEN` | none | Token from BotFather. Required. |
| `WEBHOOK_BASE_URL` | `RENDER_EXTERNAL_URL` | Public base URL of the service. |
| `WEBHOOK_SECRET` | none | Checked on every Telegram request. |
| `CRF` | `28` | Quality. Lower is better and bigger. 24 to 32 is a good range. |
| `PRESET` | `medium` | x265 speed. `fast` is quicker, `slow` is smaller. |
| `MAX_JOBS` | `1` | How many encodes run at the same time. |
| `MAX_INPUT_MB` | `20` | Largest accepted input file. |
| `MAX_OUTPUT_MB` | `50` | Largest file the bot will send. |
| `ENCODE_TIMEOUT_SECONDS` | `1800` | Stop a job that runs too long. |
| `POLLING` | `0` | `1` runs long polling instead of a webhook. |
