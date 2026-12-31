# Technical overview

## Architectural goals

UmaClubBot combines two workloads in one Discord application: scheduled club administration and interactive turn-based races. The design keeps identification, authorization, database state and race logic outside most presentation handlers. This makes it possible to test gameplay and scheduled workflows without connecting a real Discord bot.

## Service boundaries

- **Discord Bot/bot.py**: Discord commands, component handlers, scheduled synchronization, presentation and startup.
- **Game/club_context.py, Game/club_verification.py, Game/linking.py**: scoped authorization, verified membership, club identity and account ownership. A game account survives an authorized club membership or Discord identity change.
- **Game/race_engine.py, Game/race_views.py, Game/raid_bosses.py, Game/legend_races.py**: turn resolution, race state, challenge and PvE flows.
- **Game/legend_matchup_content.py**, **Game/race_dialogue.py**, **Game/race_result_dialogue.py**: 147 explicitly researched encounter records with independent outcome branches and stable per-Legend title metadata. The same definition drives intro and outcome dispatch without mismatched IDs. Historical evidence and actual race conditions are independently checked.
- **Game/economy.py, Game/inventory.py, Game/carat_balance.py**: player resources and atomic mutation. Ledger changes and reward state are tied to their enclosing transactions.
- **Game/scenario_catalogue.py, Game/scenario_links.py**: select the latest released Global training scenario from public catalogue metadata; map linked character IDs to released support-card variants; reconcile affected builds safely. **Game/scenario_notices.py** and **Game/scenario_notice_views.py** implement durable, owner-bound acknowledgements and a targeted DM/fallback flow.
- **Game/uma_moe_client.py and gacha/gacha_import.py**: provider requests and data cache refresh; shared request handling, validation and recovery.
- **Game/database.py and migrations/**: SQLite and PostgreSQL persistence, versioned migration contracts.

## Why the data model matters

The same player's collection and progress may outlive a club installation. Club-specific reports and rewards must remain scoped to the club that earned them, whereas game resources belong to the player's account. Reward ledgers and unique references make retries safe. Races reserve attempts or wager balances before start and reconcile their outcome without double spending.

Scenario-linked support cards illustrate the same approach: released Global cards are discovered by stable character IDs. A durable baseline and transaction prevent malformed or unavailable provider data from silently changing equipped decks. Only affected Pal/Group cards are removed; regular stat supports remain. The same transaction creates user-specific acknowledgement notices, and race entry checks the pending notices before charging wagers or consuming attempts. DM delivery is claimed atomically and unavailable DMs have a command-based fallback.

## Real verification

The project includes regression and PostgreSQL integration tests for authorization, concurrent challenge and attempt reservations, settlement, currency and item mutations, account recovery, report/counter atomicity, provider cancellation, and stat calculation. Test fixtures use synthetic accounts and ephemeral databases.

A passing offline suite provides evidence for these behaviors. It is not a guarantee of production uptime, perfect game balance, or exhaustive correctness; live deployment and user-acceptance tests are deliberately outside this reviewer snapshot.

## Demonstration

The [offline demo](demo/README.md) runs the genuine race engine with six fictional racers and generates actual public and private Discord embed/component payloads. The README uses an offline rendering of the actual race-message and weekly-report payloads with fictional data. The browser replay requires no installation, and the terminal demo runs the actual race engine interactively. No external Discord connection is needed.
