# Project tour

1. **Read the [README](../README.md)** for the project's motivation, racing and club-management examples.
2. **Try the [offline demos](demo/README.md)**. Explore a fictional club across a month (actual command, quota, chart and report outputs), compare weekly policies, or customize and play a six-racer exhibition using the actual Python engine. The race replay uses recorded engine output. None need a Discord account or access to the live bot.
3. **Explore a few source files**:
   - [Race rules](../Game/race_engine.py) and [Discord race views](../Game/race_views.py)
   - [Weekly reporting](../club/weekly_report.py) and [account recovery](../Game/linking.py)
   - [Atomic race attempts](../Game/attempt_reservations.py) and [carat balance](../Game/carat_balance.py)
   - [Automatic scenario catalogue](../Game/scenario_catalogue.py)
   - [Historical race research](legend_race_research.md) and [matchup definitions](../Game/legend_matchup_content.py)
4. **Review the [technical overview](TECHNICAL_OVERVIEW.md)** for database transactions, permissions, data-provider safety and test scope.
5. **Verify locally** with the pinned requirements, then `python scripts/verify_release.py`. A dedicated disposable PostgreSQL database may be supplied as documented.

This repository is a privacy-preserving review copy of a working application under development, not an invitation to connect to a live production bot.
