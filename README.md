# AI Image Detector

Manual image checks in Discord using Content Credentials (C2PA) and Sightengine.

## 1. Create the Discord bot
1. At https://discord.com/developers/applications, create a **New Application** (use a test bot).
2. Under **Bot**, reset and copy the token.
3. Under **OAuth2 > URL Generator**, select the `bot` and `applications.commands` scopes, then open the generated URL and add the bot to your test server.
4. In Discord, turn on **Settings > Advanced > Developer Mode**, right-click your server and **Copy Server ID**.

## 2. Get Sightengine keys
Sign up at https://sightengine.com and copy the API user and API secret.

## 3. Install (Python 3.10+)
Run these in the project folder.

Windows (PowerShell):

    py -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    copy .env.example .env

macOS / Linux:

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    cp .env.example .env

Fill in the four values in `.env`.

## 4. Download the C2PA trust lists
Without these, every signer is reported as "not on the trust list". On Windows, type `curl.exe` instead of `curl`.

    mkdir trust
    curl -L -o trust/C2PA-TRUST-LIST.pem https://raw.githubusercontent.com/c2pa-org/conformance-public/main/trust-list/C2PA-TRUST-LIST.pem
    curl -L -o trust/C2PA-TSA-TRUST-LIST.pem https://raw.githubusercontent.com/c2pa-org/conformance-public/main/trust-list/C2PA-TSA-TRUST-LIST.pem

## 5. Run
Windows: `.venv\Scripts\python bot.py`

macOS / Linux: `.venv/bin/python bot.py`

## Use
- Right-click (or long-press) a message with an image, then **Apps > Check image**.
- Or run `/check` and attach an image.

Only you see the result. Images that C2PA doesn't confirm as AI are sent to Sightengine (5 operations each).

## Troubleshooting
- **Commands missing:** check `GUILD_ID` and the `applications.commands` scope, then restart Discord (Ctrl+R).
- **"Pixel analysis: not run":** the terminal shows the reason (`bad_keys`, `quota`, `too_large`, `throttled` or `error`). After fixing keys, restart the bot.

## Tests

    python -m pip install pytest
    python -m pytest

## Not built yet
Automatic checks, caching, settings and admin commands, `/status`, `/help`, usage tracking and host limits.
