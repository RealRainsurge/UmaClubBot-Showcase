# Development and production configuration

UmaClubBot reads secrets from environment variables. It can still read
non-secret single-club settings from private JSON files during Phase 0, but
neither private file belongs in Git.

## Files that are safe to commit

- `.env.example` contains placeholders only.
- `config.example.json` documents the optional root configuration shape and
  intentionally contains no API key.
- `Discord Bot/config.example.json` documents channel configuration with empty
  values.

Never put a real token, API key, channel setup, player database, member roster,
or report history into an example file.

## Development configuration

Automated development and regression tests mock Discord and uma.moe. They do
not need a bot token or API key and must not use the production key. Example Club
is the current real-world testing club on the production service, so there is
no separately connected staging bot at this time.

If a real non-production Discord/API service is introduced later, it must use
separate credentials rather than sending development traffic through the
production identity.

Export these values in the terminal before starting the bot:

```text
export DISCORD_BOT_TOKEN="development Discord bot token"
export UMA_MOE_API_KEY="development uma.moe API key"
export UMA_MOE_REQUEST_INTERVAL_SECONDS="1.05"
export UMA_MOE_CIRCLE_ID="development circle ID"
export UMACLUB_PASS_QUOTA="21000000"
export UMACLUB_WARNING_QUOTA="18000000"
export BOT_OWNER_ID="your Discord user ID"
export TAZUNA_SUPPORT_GUILD_ID="official support server ID"
export TAZUNA_VERIFICATION_CHANNEL_ID="verification channel ID"
```

Copy the Discord example to the ignored private configuration file and fill in
development-server channel IDs:

```text
cp "Discord Bot/config.example.json" "Discord Bot/config.json"
```

Approved Discord installations read their circle ID and quotas from the
database. `UMA_MOE_CIRCLE_ID`, `UMACLUB_PASS_QUOTA`, and
`UMACLUB_WARNING_QUOTA` remain fallback values for standalone legacy scripts.
If you use a private root `config.json` for those scripts, copy
`config.example.json` to `config.json`; never add an API key to it.

The application does not automatically read `.env`. `.env.example` is a list
of required names, not a secret loader. Use shell exports, a development task,
or your IDE's private environment configuration.

## Production configuration

Use the production Discord application and the one production uma.moe API key
for the entire bot service.

Store these only in the hosting provider's secret/environment manager:

- `DISCORD_BOT_TOKEN`
- `UMA_MOE_API_KEY`

The optional `UMA_MOE_REQUEST_INTERVAL_SECONDS` setting defaults to `1.05`.
Do not lower it in production without coordinating with the uma.moe owner.

Store the bot-owner ID as a production environment variable:

- `BOT_OWNER_ID`
- `TAZUNA_SUPPORT_GUILD_ID`
- `TAZUNA_VERIFICATION_CHANNEL_ID`

Circle IDs, quotas, guilds, roles, and channel IDs belong to each installation
record in the database. A private `Discord Bot/config.json` may still contain
the current local Discord emoji/owner setup; do not put it in Git or a release
ZIP.

The production service uses one Discord token and one replacement uma.moe API
key. Do not create keys per club and do not expose either value to a browser or
public website. Local automated tests require neither value.

## Hosted runtime configuration

Phase 8 adds these non-secret process settings:

- `UMACLUB_ENVIRONMENT=production`
- `UMACLUB_RELEASE=<deployed Git tag or commit>`
- `UMACLUB_DATABASE_ENGINE=sqlite` before cutover, then `postgresql` only after
  the full cutover gate passes;
- `UMACLUB_DATABASE_PATH=/data/game_data.db` for the interim persistent SQLite
  volume;
- `UMACLUB_HEALTH_HOST=0.0.0.0` and `UMACLUB_HEALTH_PORT=8080`;
- `UMACLUB_LOG_FORMAT=json` and `UMACLUB_LOG_LEVEL=INFO`.

Backup operations additionally use:

- `UMACLUB_BACKUP_KEY`, a secret URL-safe base64 256-bit encryption key;
- `UMACLUB_BACKUP_ROOT=/backups`, stored on private persistent storage;
- `UMACLUB_BACKUP_DAILY_RETENTION=30`;
- `UMACLUB_BACKUP_MONTHLY_RETENTION=12`.

The hosted backup job replicates only encrypted recovery points to a private
Cloudflare R2 bucket. It additionally requires:

- `UMACLUB_R2_ACCESS_KEY_ID` and `UMACLUB_R2_SECRET_ACCESS_KEY`, from a token
  restricted to Object Read & Write access on that backup bucket;
- `UMACLUB_R2_ENDPOINT`, the credential-free HTTPS S3 endpoint;
- `UMACLUB_R2_BUCKET`, the private bucket name;
- `UMACLUB_R2_PREFIX=umaclubbot/production`;
- `UMACLUB_BACKUP_MAX_AGE_HOURS=26` for the independent freshness check.

The backup job uploads the encrypted artifact and authenticated manifest,
downloads both again, decrypts and inspects them, enforces the 30-daily and
12-monthly policy remotely, and only then updates the freshness marker. The
R2 access secret and `UMACLUB_BACKUP_KEY` are different credentials and must
be kept separately.

Generate the key once with `python scripts/generate_backup_key.py`, enter it
directly into the host secret manager, and keep a protected recovery copy
separate from the database and backup volume. Losing this key makes every
encrypted backup unrecoverable.

`DATABASE_URL` and `UMACLUB_DATABASE_ENGINE=postgresql` are supported by the
Phase 8 bridge release but remain reserved for the controlled PostgreSQL
cutover in `POSTGRESQL_CUTOVER_RUNBOOK.md`. Do not set either on the current
Live service merely because the variables appear in the example.
PostgreSQL restore drills use a separate `RESTORE_DATABASE_URL` that must point
to an empty, disposable database and never to Live.

Pull-request and release CI use `TEST_POSTGRES_DATABASE_URL` for an ephemeral
PostgreSQL 16 service. Never point this variable at Live. The cutover command
reads the target only from `DATABASE_URL` and requires a separate exact
SHA-256 argument for its frozen SQLite source.

The hosted container does not require `Discord Bot/config.json`. Approved club
bindings live in the database and the service-wide owner/support IDs come from
environment settings.

`render.yaml` records the intended production topology: one Singapore web
service, Render PostgreSQL 16, a daily encrypted backup job, and an hourly
freshness check. The web service has a small persistent disk only to force
stop-before-start deployments; production data remains in PostgreSQL and R2.
This prevents two copies of the Discord bot from using the same token during
a normal overlapping deployment.

## Existing private runtime data

The Phase 0 workspace keeps the current database, roster, reports, historical
snapshots, and Discord channel configuration outside the Git repository in a
separate `private_runtime` directory. Overlay those files only in a trusted
deployment/working copy; `.gitignore` prevents them from entering commits.

The old root configuration containing the exposed API key is quarantined
outside the repository. It must not be restored. Set the replacement key only
through `UMA_MOE_API_KEY` after rotation.


## Automatic scenario-linked support cards

`Game/scenario_linked_cards.json` uses `"mode": "auto"` by default. The bot
reads GameTora's scenario catalogue and support cards during its normal
12-hour data refresh, and checks the cached data every minute. It selects
the most recent scenario whose published **Global** start timestamp has
passed; Japanese releases and unreleased Global scenarios are excluded.
It resolves scenario-linked character IDs to all of their Global-released
support card variants, including friend/group supports. Cards without a
Global release date or with a future release date are excluded.

The compact catalogue is stored in the ignored runtime Gacha Data directory.
The active card IDs and scenario metadata are recorded transactionally in
`game_metadata`; the previous committed links survive an unavailable,
invalid, or stale provider response. An unchanged scenario-link set will
not trigger a reset. When a card's linked status changes, ordinary equipped
stat supports remain equipped and the affected builds are recalculated; only
affected Pal/Group supports are automatically unequipped with their allocation
cleared. Initial baseline creation does not clear decks.

Affected trainers receive a durable private scenario notice with an
owner-only **I understand** button. Before acknowledging, they cannot start
or join new PvP, URA, Legend, Raid, or practice races. Already-started races
may finish. Team editing remains available to replace/reallocate cards.
Discord DM failures do not permanently block a player: use `!scenarioack`
in the configured game channel to acknowledge the oldest pending notice.
Each notification revision is acknowledged separately. A stale button
cannot acknowledge a newer update. Delivery is attempted once per notice
and the fallback prevents indefinite retries or unwanted messages.

To override automatic selection, set `"mode": "manual"` and provide
`support_card_ids` (preferred) or existing `support_cards` names. A list
without a mode is also interpreted as manual for compatibility. The
existing manual entries are retained as the fallback on a fresh database
if automatic metadata is unavailable. No extra provider credentials are
required. Never copy the runtime catalogue or active database into source
control.

Data source: [GameTora scenario list](https://gametora.com/umamusume/scenarios)
and the corresponding public GameTora data manifest.
