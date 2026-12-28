# AI Image Detector
## Software Requirements Specification

*Version 1.2, December 28, 2026.*

---

# Overall Description

## Description

AI Image Detector is a Discord bot for one small public server. It checks uploaded images for signs of AI generation and replies when it finds something. It uses up to two checks, running the free local one first:

| Check | Tool | What it finds | Limits |
|---|---|---|---|
| Content Credentials | [`c2pa-python`](https://github.com/contentauth/c2pa-python), run locally | Signed C2PA data in the file: who made it, with what, and any declared AI use or watermark | Finds nothing if the data is absent or was stripped |
| Pixel analysis | [Sightengine](https://sightengine.com/docs/ai-generated-image-detection) `genai` model | A score from 0 to 1 that the image was generated or edited by AI | An estimate that can be wrong; ignores metadata and watermarks |

Neither check reads SynthID watermarks from pixels.

**Objectives**
- Check every supported image posted in monitored channels.
- Report findings clearly.
- Spend API credit only when needed.
- Prevent charges on any service that has a card on file.

**Accompanying documentation**
- `/help` command: what results mean and their limits.
- README for the administrator: setup on a personal computer and on Google Cloud, configuration and troubleshooting.
- Privacy notice: images are sent to Sightengine.

## Scope

**In scope**
- PNG, JPEG and WebP attachments in channels and threads enabled by an administrator.
- Automatic and on-demand checks.
- Administrator controls for the bot and each service.
- One server, run by its owner.

**Out of scope**
- GIF, video, audio, image links, embeds and DMs.
- Pixel-level SynthID detection.
- Deleting messages or punishing users.
- Checking edited messages.
- Use by other servers.

## Environments and Dependencies

|         | Development and testing           | Production                                                                     |
| ------- | --------------------------------- | ------------------------------------------------------------------------------ |
| Host    | Personal computer                 | Google Compute Engine `e2-micro` VM in `us-west1`, `us-central1` or `us-east1` |
| Discord | Separate test bot and test server | Live bot and public server                                                     |
| Process | Run manually                      | `systemd` service that restarts on failure or reboot                           |
| Secrets | Local `.env` file, not committed  | `.env` file readable only by the service account                               |

- **Software:** Python 3.10+, `discord.py`, `c2pa-python`, SQLite.
- **Discord:** Message Content intent; View Channel, Send Messages, Send Messages in Threads, Read Message History, Embed Links.
- **Sightengine:** API user and secret. Development and production share one free allowance, so automated tests use saved responses.

## Limits and Costs

| Limit | Value |
|---|---|
| Sightengine free plan | 2,000 operations a month, 500 a day |
| Images (5 operations each) | About 400 a month, 100 a day |
| Sightengine request rate | 1 per second |
| Sightengine image size | 12 MB and 64 megapixels |
| Google Cloud free tier | 1 `e2-micro` VM, 30 GB standard disk, 1 GB outbound data a month |

**Google Cloud charge protection.** Google Cloud needs a card on file.
- The bot tracks the VM's outbound data each month from its network counters.
- At 80% of 1 GB it sends an warning in the same channel. At 95% it stops all checks and replies until the next month and logs this. `/status`, `/config` and `/help` still work.
- Use a **standard** persistent disk, not the default balanced disk, and an eligible region.
- Set a budget alert. An alert does not cap spending, and the bot's limit covers outbound data only.
- An external IPv4 address may be billed (list price $0.005 an hour, about $3.65 a month). Check the billing report in the first days.

## Performance and Reliability
- Reply within 10 seconds for 95% of images when not queued.
- Send Sightengine the image's Discord link, not the file, to save outbound data. Upload the file only if the link fails.
- A failed check must not crash the bot or affect the original message.
- In automatic checks, stay silent if the bot cannot process an image. Log the reason.
- Delete downloaded images after checking. Cache results by SHA-256 hash for 30 days.

---

# Use Cases

## UC-1: Automatically check an uploaded image

**Why it matters:** this is the bot's core function and uses most of the quota.

| Field | Detail |
|---|---|
| Primary actor | Server member |
| Level | User goal |
| Preconditions | Bot is online; channel is monitored; permissions and keys are valid |
| Success end condition | The needed checks run, and any finding is posted |
| Failure end condition | No result is implied; the original message is untouched; the error is logged |
| Trigger | A message with an image attachment is posted |

**Main success scenario**
1. Member posts an image.
2. Bot confirms it is on, and checks the channel and file type.
3. Bot downloads the image and computes its hash.
4. Bot reads C2PA data with `c2pa-python`.
5. If C2PA does not confirm AI, Bot requests a `genai` score from Sightengine.
6. Bot caches the result.
7. Bot replies if there is a finding.

C2PA **confirms AI** when it has a valid signature and declares AI generation, AI editing or an AI watermark. Sightengine is then skipped to save credit.

A **finding** is C2PA confirming AI, or a Sightengine score of 0.80 or higher.

**Extensions and failure handling**

"Silent" means no reaction or reply. A service that is turned off is skipped.

| No. | Condition | Remedy |
|---|---|---|
| 2a | Unsupported type | Ignore. Do not log. |
| 2b | Bot is turned off | Ignore. |
| 3a | Download fails | Retry once, then stay silent and log. |
| 3b | Result is cached | Use it and go to step 7. |
| 4a | No C2PA data | Continue to step 5. |
| 4b | C2PA data is invalid or unreadable | Log, ignore its claims and continue. |
| 4c | Signature is valid but the signer is not trusted | Treat as confirmed and note the signer is not on the trust list. |
| 5a | Sightengine cannot fetch the link | Upload the file instead. |
| 5b | Over 12 MB or 64 megapixels | Stay silent and log. |
| 5c | `429` throttled | Retry after 4, 8 and 16 seconds, then stay silent and log. |
| 5d | Daily or monthly limit reached | Stay silent and log. C2PA checks continue. |
| 5e | Keys rejected | Stay silent and log. Stop Sightengine calls until restart or re-enabled. C2PA checks continue. |
| 5f | Server error or timeout | Retry once, then stay silent and log. |
| 7a | Original message deleted before the reply | Post the finding in the channel without a reply link. |
| 7b | Original message deleted after the reply | Keep the reply. |
| 7c | Bot lacks permission to reply | Log and show in `/status`. |
| 7d | Wrong verdict | No complete remedy exists. Word Sightengine results as estimates and tune the threshold. |
| 7e | C2PA stripped before upload | No remedy. Sightengine still checks the pixels. |

**Variations**
- Several images in one message: check each and send one combined reply.
- Image in a thread: inherit the parent channel's setting.

## UC-2: Check an image on demand

**Why it matters:** it shows the result when the bot stayed silent, and covers older or unmonitored posts.

| Field | Detail |
|---|---|
| Primary actor | Server member |
| Level | User goal |
| Preconditions | Bot is online and can read the message |
| Success end condition | The requester privately sees the results |
| Failure end condition | The requester privately gets "No result available"; the reason is logged |
| Trigger | Requester selects **Apps → Check image** from a message's menu |

**Main success scenario**
1. Requester selects the command on a message.
2. Bot acknowledges privately.
3. Bot validates and downloads each image.
4. Bot uses cached results, or runs C2PA and then Sightengine if needed.
5. Bot shows the report to the requester.

**Extensions and failure handling**

| No. | Condition | Remedy |
|---|---|---|
| 2a | Bot is turned off | Reply privately "The bot is off". |
| 3a | No supported image | List supported formats. |
| 3b | Image cannot be processed or downloaded | Reply privately "No result available" and log. |
| 4a | Sightengine is off, fails or cannot be used | Show C2PA results and "Pixel analysis: not run". Log the reason. |
| 5a | Interaction expired | Log. The requester can run the command again. |

Discord shows an error if a command gets no answer, so manual checks always get a private response.

**Variations**
- `/check image:<file>` instead of the message menu.

---

# Feature List

| ID   | Requirement                                                                      | Priority |
| ---- | -------------------------------------------------------------------------------- | -------- |
| F-01 | Automatically check new images in monitored channels.                            | Must     |
| F-02 | Read and validate C2PA data with `c2pa-python`.                                  | Must     |
| F-03 | Score images with Sightengine `genai` only if C2PA does not confirm AI.          | Must     |
| F-04 | Reply only when there is a finding.                                              | Must     |
| F-05 | Label pixel results as estimates; never claim an image is "not AI".              | Must     |
| F-06 | Offer manual checks by message menu and `/check`, with no per-person limit.      | Must     |
| F-07 | Let a configurable role act as bot administrators.                               | Must     |
| F-08 | Let administrators turn the bot and each checking service on or off.             | Must     |
| F-9  | Protect card-on-file services from charges, as described under Limits and Costs. | Must     |
| F-10 | Queue Sightengine requests to 1 per second.                                      | Must     |
| F-11 | Handle errors as in the use cases; never post error messages in channels.        | Must     |
| F-12 | Show status to everyone.                                                         | Must     |
| F-13 | Keep settings and usage counts across restarts.                                  | Must     |
| F-14 | Cache results for identical files.                                               | Should   |
| F-15 | Explain results in `/help`.                                                      | Should   |
| F-16 | Tell members that images go to a third party.                                    | Must     |

---

# UI

The interface is Discord only.

| Command                                | Who                          | Purpose                                |
| -------------------------------------- | ---------------------------- | -------------------------------------- |
| `/check image:<file>`                  | Everyone                     | Check an image                         |
| **Apps → Check image**                 | Everyone                     | Check a posted image                   |
| `/status`                              | Everyone                     | On/off state, service health and usage |
| `/help`                                | Everyone                     | Meaning and limits of results          |
| `/config adminrole <role>`             | Server owner, administrators | Choose the administrator role          |
| `/config channel add\|remove`          | Administrators               | Choose monitored channels              |
| `/config threshold <0-1>`              | Administrators               | Set the score that triggers a reply    |
| `/bot on\|off`                         | Administrators               | Turn checking on or off                |
| `/service <c2pa\|sightengine> on\|off` | Administrators               | Turn a service on or off               |

The server owner always has administrator rights. Until a role is set, members with Manage Server can set it.

**Example replies**

A finding is one line naming only the check that found it:

> **This image may be AI-generated or AI-edited, you should check with SynthID** (pixel analysis score 0.94 out of 1)
> *This is an automated estimate and can be wrong.*

> **Content Credentials say AI was used** (made with `ExampleTool`; signer is not on the trust list)
> *This is an automated estimate and can be wrong.*

With no finding, or an incomplete check, the report shows both checks:

> **No signs of AI found (not guaranteed AI free)**
> **Pixel analysis:** score 0.10 out of 1
> **Content Credentials:** none found
> *This is an automated estimate and can be wrong.*

**Result headings**

| Situation | Heading | Automatic reply |
|---|---|---|
| C2PA confirms AI | Content Credentials say AI was used | Yes |
| Score at or above threshold | May be AI-generated or AI-edited, check with SynthID | Yes |
| Neither | No signs of AI found (not guaranteed AI free) | No |
| A check could not run and nothing was found | Manual only: Check incomplete | No |
