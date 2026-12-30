# UmaClubBot (Tazuna Bot)

A Discord bot I developed for the Umamusume community. It combines tools for managing clubs with a turn-based racing game of my own design.

**Creator and lead developer:** [Rainsurge](https://github.com/RealRainsurge)

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![Discord](https://img.shields.io/badge/discord.py-Bot-5865F2?logo=discord&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)

## Why I made this

I play **Umamusume: Pretty Derby**, a game about training and racing characters based on real racehorses. Players can join clubs, earn fans and compete for club rankings. Managing an active club means keeping track of members, their contributions and club results over time.

Many of these clubs use **Discord**, a platform where communities chat in shared spaces called servers. I wanted to make it easier to run a club while giving its members something they could play together. I developed a bot that automates club tasks and also has its own racing and collection system, played through Discord messages, commands and buttons.

Community members have also supported the project through [Ko-fi](https://ko-fi.com/rainsurge), helping cover hosting and database costs.

## Club management

![Example weekly club report](docs/images/weekly-report-actual.png)

Each club can set its own activity goals, warnings, and report settings. The bot tracks fan contributions and generates weekly and monthly reports and rewards. Owners and officers have different permissions, and multiple clubs can be managed independently.

The example above comes from the actual weekly reporting function; all six member names and figures are fictional. One of the challenges in implementing reports is handling retries safely: a bot restart should never give someone the same monthly reward twice.

### Try club management

**[Explore a fictional club's month](docs/demo/club-progress.html)**: download the HTML file using GitHub's Download raw file button and open it in a browser. Advance through the month with twelve fictional members, inspect the actual roster, monthly leaderboard, quota progress, graphs, and weekly and monthly reports. The data is fictional, but the command and report functions are real.

**[Compare weekly quota policies](docs/demo/club-demo.html)**: change the club's activity policy and see how its members' pass, warning and strike statuses change. Both browser demos work offline with no setup.

If you want to try arbitrary thresholds in the actual Python code, install the project's requirements and run:

```bash
python docs/demo/club_report_demo.py --pass-quota 15000000 --warning-quota 9000000
```

The demo uses fictional member history, not a real club or database.

## The racing game

I wanted racing to work in a chat rather than simply copy the original game. I designed a turn-based system where two teams of three racers compete. Players make decisions for each racer every turn: run towards the finish line, recover stamina, or push an opponent who is close enough. Their stats, stamina and positions affect the outcome.

![The bot's race display and private action panel](docs/images/race-interface-actual.png)

Left: the shared race message. Right: the private menu where a trainer chooses actions for their three racers. This is an offline rendering of the bot's actual generated messages, with fictional racers and Unicode emoji instead of the live server's custom emoji.

Racers and support cards can be collected and equipped to change their stats. Players can challenge each other, race against computer-controlled opponents, earn currency, and take part in leagues and other activities.

### Try it without Discord

- **No installation:** [Download the browser replay](docs/demo/race-replay.html) and open it in a browser. Step through three recorded races and inspect the real bot's race interface.
- **Play an exhibition in your browser:** download or clone the repository and run the Python race demo from its root. It uses only Python's standard library and the project's actual race engine.

```bash
python docs/demo/serve_race.py
```

The browser opens a local exhibition. Set the Speed, Stamina, Power, Guts and Wit of all six racers, choose turf or dirt and a race distance from 1,000 to 3,600 metres, or randomize the setup. Make decisions each turn (Run, Recover, or Push when available), or let the computer finish the race.

For a terminal version, run `python docs/demo/play_race.py` (add `--setup` for manual setup, or `--auto` to automate a race). Neither version connects to Discord or needs an account, database, game currency or real player data. The exhibition uses fictional racers with neutral aptitudes and no equipped cards; the actual racing rules determine the outcome.

### Try the minigames

**[Download the fishing and card collection demo](docs/demo/minigames-demo.html)** and open it in your browser. Choose hidden fishing spots, discover different fish and collect them; or draw fictional trainee and support cards and inspect their stat bonuses. These activities use game-derived rules and example card pools. The sandbox is free and unlimited with **no real money or in-game currency** involved; it is separate from the live game and the race exhibition.

## Some other parts of the project

**Keeping up with the original game.** New training scenarios in Umamusume change which support cards receive special bonuses. I originally kept those links up to date manually. The bot now detects the newest released Global scenario, recalculates affected builds and informs players about changes. If the game data is temporarily unavailable, it retains the previous valid configuration.

**Historical races.** I look at the real horses' results, the abilities of each character's outfit in Umamusume and the other horses they raced against. This helps me choose appropriate races, rivals and titles. I also want titles to make sense when the player changes the result of a historical race. The current project includes 97 Legend outfit configurations and 147 matchup records, one of which is explicitly fictional. [Race research and selection notes](docs/legend_race_research.md).

## How it works

The project is written in Python using discord.py, with PostgreSQL for the running bot and SQLite for local development. I separate the Discord interface from game rules and storage so the game can be tested without connecting to Discord.

```mermaid
flowchart LR
    D[Discord community] <-->|Commands, messages, buttons| B
    subgraph R["Render cloud hosting"]
        B[Python bot / discord.py] --> A[Club identity and permissions]
        A --> C[Club management and reports]
        A --> G[Race engine and game systems]
        S[Scheduled sync and reporting jobs] --> C
        K[Validated game-data cache] --> C
        K --> G
    end
    U[External game-data providers] --> K
    C --> P[(PostgreSQL)]
    G --> P
    T[Offline integration tests] --> L[(Disposable SQLite and PostgreSQL)]
```

The running bot is hosted on Render. Player progress, club settings and rewards are saved in PostgreSQL, while external game data is fetched and cached separately. The test suite uses disposable databases, not the live service.

| Directory | What's inside |
| --- | --- |
| [`Discord Bot/`](Discord%20Bot/) | Commands, interactive messages and scheduled tasks |
| [`Game/`](Game/) | Race engine, gameplay, club services and persistence |
| [`Legend Data/`](Legend%20Data/), [`Raid Bosses/`](Raid%20Bosses/), [`World Bosses/`](World%20Bosses/) | Races and encounter data |
| [`migrations/postgresql/`](migrations/postgresql/) | Database schema changes |
| [`tests/`](tests/) | Automated regression and integration tests |
| [`docs/`](docs/) | Further explanations, research and playable demo |

The trickier parts include handling several players interacting with the bot at once, keeping their currency and items consistent, and making sure each club's information is only accessible to the right people. I use transactional database updates and automated regression tests for these cases.

The December 30, 2026 release passed **346 automated tests** on SQLite and PostgreSQL. The separate sanitized portfolio copy passed the same suite. You can reproduce the offline test run after installing the requirements:

```bash
python scripts/verify_release.py
```

[Technical overview](docs/TECHNICAL_OVERVIEW.md) · [Verification details](docs/VERIFICATION.md) · [GitHub Actions](https://github.com/RealRainsurge/UmaClubBot-Showcase/actions)

## My role and what I'm working on next

I created UmaClubBot, wrote Python code for it myself, and continue to develop and maintain it. My work spans the club systems, game mechanics, race balancing, historical matchup research and feature design. I set the rules, review the results and decide how the project develops. I use AI-assisted coding tools during development and for debugging, refactoring, testing and documentation, including help with this README.

I'm still working on the bot. I want to make it easier for more clubs to use it, give the racers and support cards more distinct gameplay, and eventually provide club leaders with a web interface. See the [roadmap](UMA_CLUB_BOT_CLUB_ROADMAP.md).

## About this public copy

This is a standalone review snapshot of the project, based on the [verified public portfolio revision](https://github.com/RealRainsurge/UmaClubBot-Portfolio/tree/53ae1fff56acd158a27a5861d93eb836d1edd0ca). Earlier public revisions are available in the [portfolio repository's history](https://github.com/RealRainsurge/UmaClubBot-Portfolio/commits/main/). The working bot is live and maintained separately. I removed credentials, private club data, deployment identifiers, original third-party artwork and private Git history. All examples use fictional accounts.

UmaClubBot is an independent fan project, not affiliated with Umamusume or Cygames. Game-data references: [uma.moe](https://uma.moe/) and [GameTora](https://gametora.com/). See [the privacy and asset notes](docs/PORTFOLIO_BOUNDARY.md).
