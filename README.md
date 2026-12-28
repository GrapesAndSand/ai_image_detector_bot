# AI Image Detector

A Discord bot for one server that checks images for signs of AI, using Content Credentials (C2PA) and Sightengine.

## Setup on a personal computer

### 1. Create the Discord bot
1. At https://discord.com/developers/applications, create a **New Application**. Use a separate one for testing.
2. Under **Bot**, copy the token and turn on the **Message Content Intent**.
3. Under **OAuth2 > URL Generator**, select `bot` and `applications.commands`, then the permissions **View Channels, Send Messages, Send Messages in Threads, Read Message History, Embed Links**. Open the URL to add the bot.
4. In Discord, turn on **Settings > Advanced > Developer Mode**, right-click the server and **Copy Server ID**.

### 2. Get Sightengine keys
Sign up at https://sightengine.com and copy the API user and secret. Test and live bots share the free allowance.

### 3. Install (Python 3.10+)
Windows (PowerShell):

    py -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt
    copy .env.example .env

macOS / Linux:

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    cp .env.example .env

Fill in the required values in `.env`.

### 4. Download the C2PA trust lists
Without these, every signer shows as "not on the trust list". Repeat before each release. On Windows, type `curl.exe`.

    mkdir trust
    curl -L -o trust/C2PA-TRUST-LIST.pem https://raw.githubusercontent.com/c2pa-org/conformance-public/main/trust-list/C2PA-TRUST-LIST.pem
    curl -L -o trust/C2PA-TSA-TRUST-LIST.pem https://raw.githubusercontent.com/c2pa-org/conformance-public/main/trust-list/C2PA-TSA-TRUST-LIST.pem

### 5. Run
Windows: `.venv\Scripts\python bot.py`. macOS / Linux: `.venv/bin/python bot.py`.

### 6. First-time configuration in Discord
1. `/config adminrole` (needs Manage Server, or be the owner).
2. `/config channel add` for each channel to check automatically. Threads follow their parent channel.
3. Tell members that images are sent to Sightengine, and share [PRIVACY.md](PRIVACY.md).

## Commands

| Command | Who | Purpose |
|---|---|---|
| `/check`, **Apps > Check image** | Everyone | Private result for an image |
| `/status` | Everyone | On/off state, health, usage, permission problems |
| `/help` | Everyone | Meaning and limits of results |
| `/config adminrole` | Owner, admins | Choose the admin role |
| `/config channel add` / `remove` | Admins | Choose monitored channels |
| `/config threshold` | Admins | Score that triggers a reply (default 0.8) |
| `/bot on` / `off` | Admins | Turn checking on or off |
| `/service c2pa` / `sightengine` | Admins | Turn one check on or off |

## Settings in `.env`

| Setting | Default | Meaning |
|---|---|---|
| `HOST_MONITOR` | `none` | `linux_net` limits outbound data |
| `OUTBOUND_LIMIT_BYTES` | 1000000000 | Monthly allowance for `linux_net` |
| `NET_INTERFACE` | `eth0` | Interface to count |
| `DATA_DIR`, `TRUST_DIR` | `data`, `trust` | Database and trust list folders |
| `SIGHTENGINE_DAILY_LIMIT`, `_MONTHLY_LIMIT` | 500, 2000 | Operations; one image costs 5 |

Restart the bot after editing.

## Setup on Google Cloud

1. Set a **budget alert** under Billing. An alert does not cap spending.
2. Create a Compute Engine VM: type `e2-micro`, region `us-west1`, `us-central1` or `us-east1`, boot disk Debian 12, **Standard persistent disk** (not Balanced), up to 30 GB.
3. Connect with SSH and install:

        sudo apt update && sudo apt install -y git python3-venv curl
        sudo useradd --system --home /opt/ai-image-detector aibot
        sudo git clone <repository URL> /opt/ai-image-detector
        cd /opt/ai-image-detector
        sudo python3 -m venv .venv
        sudo .venv/bin/python -m pip install -r requirements.txt
        sudo cp .env.example .env

4. Download the trust lists (step 4 above, with `sudo`).
5. Find the interface with `ip route show default` (the name after `dev`, often `ens4`). In `.env`, set the required values, `HOST_MONITOR=linux_net` and `NET_INTERFACE`.
6. Protect the secrets and start the service:

        sudo mkdir -p data
        sudo chown aibot: data .env
        sudo chmod 600 .env
        sudo cp deploy/ai-image-detector.service /etc/systemd/system/
        sudo systemctl daemon-reload
        sudo systemctl enable --now ai-image-detector

7. Check the logs with `journalctl -u ai-image-detector -f`, and check the billing report in the first days.

## Charge protection
- With `linux_net`, the bot counts bytes sent each month (UTC). At 80% it posts one warning; at 95% it stops checks until next month.
- The first reading counts everything sent since the VM booted, so it can overestimate.
- It covers **outbound data only**. An external IPv4 address may be billed (about $3.65 a month at list price).
- Sightengine's free plan needs no card. The bot stops calling it at the daily or monthly limit.

## Moving hosts
Stop the bot, copy the code, `.env`, `data/bot.db` and `trust/`, install dependencies, edit the host settings, and start it. Run only one instance per bot token.

## Troubleshooting

| Problem | What to do |
|---|---|
| "Turn on the Message Content intent" | See step 1.2 |
| Commands missing | Check `GUILD_ID` and the `applications.commands` scope, then restart Discord |
| No automatic reply | Replies happen only on findings. Check `/status`, the channel list and permissions, then the logs |
| "Pixel analysis: not run" | See the logged reason. For `bad_keys`, fix `.env` and restart, or turn the service off and on |
| Every signer untrusted | Download the trust lists and restart |

## Development

    python -m pip install -r requirements-dev.txt
    python -m pytest

Tests make no live Sightengine calls. See [docs/test-checklist.md](docs/test-checklist.md) for release testing and log bugs in [docs/bug-tracker.csv](docs/bug-tracker.csv).

## Adapter guide
Interfaces are in `detector/interfaces.py`: `PixelDetector`, `Storage`, `HostMonitor`. To replace an adapter:

1. Write a class with the same methods. Keep provider codes inside a detector and SQL inside storage.
2. Add its factory to the list in `tests/test_contracts.py` and pass the tests.
3. Select it in `detector/config.py`.

A new database needs a one-time data copy. A new detector may need a new threshold, quota settings and privacy notice.
