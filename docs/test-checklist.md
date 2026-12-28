# Release checklist

Run on the test bot and server. Mark each line pass or fail.

## System tests
- [ ] AI image in a monitored channel gets a one-line finding; a normal photo gets no reply.
- [ ] Image in a thread of a monitored channel is checked.
- [ ] Two findings in one message give one combined reply.
- [ ] Unsupported files are ignored.
- [ ] Original deleted before the reply: the finding posts without a reply link.
- [ ] Send permission removed: no reply, and `/status` shows the problem.
- [ ] `/check` and **Apps > Check image** answer privately, including for unmonitored channels.
- [ ] Bot off: no automatic reply; manual check says "The bot is off".
- [ ] Each service off: the report shows "not run" for it.
- [ ] Wrong Sightengine keys: silent in channel, `/status` shows keys rejected.
- [ ] A non-admin is refused by `/config`, `/bot` and `/service`.
- [ ] Settings and usage survive a restart.
- [ ] 19 of 20 unqueued checks reply within 10 seconds.
- [ ] A live Sightengine response still matches `tests/fixtures/sightengine_success.json`.
- [ ] Linux only: a low `OUTBOUND_LIMIT_BYTES` gives one 80% warning, then stops at 95%.
- [ ] Portability: clean install on a second Linux machine using only the README and a copied database.

## Usability tasks (use only `/help` and the README)
- [ ] Member: check an image, then explain what the score and "no signs of AI found" mean.
- [ ] Administrator: set the admin role and a monitored channel.
- Record errors and unclear wording:
