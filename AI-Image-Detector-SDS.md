# AI Image Detector

**System Design Specification and Planning Document**

*Version 1.1, December 28, 2026. Based on SRS version 1.2.*

---

# System Architecture

## Overview

A single Python process runs the Discord bot. The core logic depends only on interfaces; Discord, the detection services, the database and the host are plug-in adapters chosen in configuration.

```mermaid
flowchart LR
    M[Members and admins] <--> D[Discord]
    D <--> B[Bot adapter]
    B --> C[Check pipeline]
    B --> A[Admin and status]
    C --> P[C2PA checker]
    C --> X[[PixelDetector]]
    C --> S[[Storage]]
    A --> S
    C --> H[[HostMonitor]]
    X --> SE[Sightengine adapter]
    S --> SQ[SQLite adapter]
    H --> LN[Linux network counter]
    H --> NL[No-limit monitor]
```

## Modules

| Module | Functionality | SRS |
|---|---|---|
| `bot` | Discord events, message menu, slash commands, replies | F-01, F-04, F-06, F-11 |
| `pipeline` | Validate type, download, hash, cache lookup, run checks, decide finding, delete file | F-01, F-03, F-14 |
| `c2pa_check` | Read and validate Content Credentials | F-02 |
| `detectors` | Pixel scoring, request queue, quota, retries | F-03, F-10 |
| `admin` | Roles, channels, threshold, on/off switches, `/status`, `/help` | F-07, F-08, F-12, F-15, F-16 |
| `storage` | Settings, usage and cache | F-13, F-14 |
| `host` | Outbound data tracking and limits | F-9 |
| `report` | Result headings and wording | F-05 |
| `config` | Load and validate settings at startup; wire up adapters | All |

## Interfaces

```python
class PixelDetector(Protocol):
    name: str                                    # "sightengine"
    async def score(self, image: ImageRef) -> DetectionResult: ...
    async def quota(self) -> QuotaStatus: ...
    def reset(self) -> None: ...        # retry rejected keys

class Storage(Protocol):
    async def get_settings(self) -> Settings: ...
    async def save_settings(self, s: Settings) -> None: ...
    async def get_cached(self, sha256: str, detector: str) -> CheckResult | None: ...
    async def put_cached(self, result: CheckResult) -> None: ...
    async def add_usage(self, metric: str, period: str, amount: int) -> int: ...
    async def get_usage(self, metric: str, period: str) -> int: ...
    async def purge_expired(self) -> None: ...
    async def get_state(self, key: str) -> str | None: ...   # host state
    async def set_state(self, key: str, value: str) -> None: ...
    async def close(self) -> None: ...

class HostMonitor(Protocol):
    async def usage(self) -> HostUsage: ...      # bytes used, limit, state: ok | warn | stop
```

| Type | Contents |
|---|---|
| `ImageRef` | Discord URL, local temporary path, hash, size, dimensions |
| `DetectionResult` | `status` (ok, not_run), `score` (0 to 1), `reason` (throttled, quota, bad_keys, too_large, error) |
| `CheckResult` | Hash, C2PA summary, `DetectionResult`, detector name, time |

**Rules that keep parts swappable**

- Provider-specific code, limits and error codes stay inside the adapter.
- Only the storage adapter contains SQL.
- Paths, secrets, network interface, data limit and adapter choices come from configuration.
- Cached scores are keyed by detector, so a new provider never reuses old scores.
- The `/service` choices and privacy wording use the active detector's name.

## Check pipeline

1. Stop if the bot is off, the host state is `stop`, or the file type is unsupported. Automatic checks also require a monitored channel.
2. Download (retry once) and compute SHA-256.
3. Use a cached result if it is complete for the services now on.
4. Run C2PA. If it confirms AI, skip pixel analysis.
5. Otherwise queue a detector request (1 per second). The adapter sends the URL, then uploads the file if the URL fails. It applies the SRS retry rules.
6. Cache completed checks for 30 days. Failed or skipped checks are not cached as complete.
7. Delete the file, including after errors.
8. Automatic check: reply only on a finding (one combined reply per message). Manual check: always reply privately.

## Admin and user view

| User | Commands |
|---|---|
| Everyone | `/check`, **Apps → Check image**, `/status`, `/help` |
| Administrators | `/config channel`, `/config threshold`, `/config adminrole`, `/bot`, `/service` |

The server owner is always an administrator. Until a role is set, members with Manage Server can set it. The developer manages the host: secrets, adapter choices, logs and restarts.

## Database schema (SQLite)

| Table | Columns | Notes |
|---|---|---|
| `settings` | `guild_id` PK, `admin_role_id`, `threshold`, `bot_on`, `c2pa_on`, `detector_on` | One row; threshold defaults to 0.80 |
| `monitored_channels` | `channel_id` PK, `guild_id` FK | Threads use the parent channel |
| `results` | (`sha256`, `detector`) PK, `c2pa_json`, `score`, `pixel_status`, `checked_at` | Deleted after 30 days |
| `usage` | (`metric`, `period`) PK, `amount` | Detector operations by day and month; outbound bytes by month |
| `host_state` | `key` PK, `value` | Last counter reading, boot ID, month warned |

Images, usernames and message text are not stored.

## Hosting and portability

The target is any Linux VM or home PC with Python 3.10+, run by `systemd`. No Google Cloud libraries are used.

| Setting | Google Cloud VM | Home PC or other VM |
|---|---|---|
| `HOST_MONITOR` | `linux_net` | `none`, or `linux_net` with that host's limit |
| `OUTBOUND_LIMIT_BYTES` | 1,000,000,000 | Host's allowance |
| `NET_INTERFACE`, `DATA_DIR` | Per host | Per host |

**To move hosts:** stop the bot, copy the code, `.env` and database, install dependencies, edit the settings above, and enable the service. Run only one instance per bot token.

**Outbound tracking:** `linux_net` reads the interface's sent-byte counter every minute and before uploading a file. It stores the increase, allowing for counter resets after reboot. At 80% it posts one warning per month in the channel of the check that crossed the level. At 95% it stops checks and automatic replies until the next month, and logs this. `/status`, `/config` and `/help` still work.

**Replacing an adapter:** write a class for the interface, pass its contract tests and select it in configuration. A new database also needs a one-time data copy. A new detector may need a new threshold, quota settings and privacy notice.

## Assumptions

- One server, one bot process, low traffic.
- Production hosts run Linux.
- Daily and monthly periods use UTC. The provider's own limit response overrides the local count, since development and production share the allowance.
- At 95%, manual checks still get a short private "No result available", because Discord requires an answer.
- Signer trust uses the [official C2PA trust list and time-stamping authority list](https://github.com/c2pa-org/conformance-public/tree/main/trust-list), stored as local files set in configuration and updated by the developer before each release. The interim list is not used.
- Any other card-on-file service added later needs its own limit guard.

---

# Test and Documentation Plan

# Test Plan

## a. Unit test strategy

- **Coverage:** file type and size validation; C2PA decisions (valid, invalid, absent, untrusted signer); threshold edges; report wording; permissions; retry and queue logic; quota and outbound levels, month rollover and counter reset; cache expiry.
- **Method:** `pytest` with a fake clock, fake adapters, sample images and saved Sightengine responses. No live calls.
- **Frequency:** before every commit.

## b. System test strategy

- **Coverage:** UC-1 and UC-2 including every extension, all commands, settings kept after restart, and the 10-second target for 95% of unqueued images.
- **Contract tests:** one shared suite that every `Storage`, `PixelDetector` and `HostMonitor` adapter must pass.
- **Method:** checklist on the test bot and server, with faults simulated by fake adapters. A few live Sightengine calls confirm the response format. 
- **Portability:** a clean install on a second Linux machine using only the README and a copied database.
- **Frequency:** before each release; portability also after any hosting change.

## c. Usability test strategy

- **Coverage:** can members run a manual check and understand that scores are estimates and "no signs found" does not mean "not AI"? Can an administrator set up the role and channels?
- **Method:** the developer is the only tester. Run short member and administrator tasks on the test server, using only `/help` and the README. Record errors and unclear wording.
- **Frequency:** once before release, and after major changes to commands or wording.

## d. Adequacy of test strategy

Unit tests cover decision logic, system tests cover the use cases against real Discord, contract tests protect swappability, and usability tests look for unclear wording. With one tester, they cannot show how other members will read results. Each "Must" requirement needs at least one passing test before release. These tests do not measure Sightengine's detection accuracy.

## e. Bug tracking mechanism and plan of use

A shared spreadsheet with these columns: ID, date, reporter, description, steps to reproduce, severity, requirement ID, status, fix version, notes.

- **Status:** New → Open → Fixed → Verified → Closed.
- **Severity:** High (crash, charge risk, wrong permissions), Medium (feature fails), Low (wording, cosmetic).
- **Use:** log every bug from testing and members; review weekly; no open High bugs at release; add a test for each fixed bug where practical.
- Never record tokens or keys.

# Documentation Plan

| Document | Audience | Contents |
|---|---|---|
| `/help` | Members | Commands, result meanings, limits, third-party image sharing |
| Privacy notice | Members | What is sent to whom; what is stored and for how long |
| README | Administrator and developer | Setup (home PC, Google Cloud), configuration, commands, moving hosts, charge protection, troubleshooting |
| Adapter guide (README section) | Developer | Interfaces, contract tests, replacing a detector or database |
