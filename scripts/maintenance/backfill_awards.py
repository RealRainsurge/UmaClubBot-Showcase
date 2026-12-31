"""Rebuild monthly awards into Phase 4 club-scoped database state."""

import argparse

from club.awards import calculate_awards
from Game.club_state import (
    load_historical_months,
    load_members,
    save_monthly_awards,
)


def rebuild_monthly_awards(club_id):
    history = load_historical_months(club_id)
    members = load_members(club_id)
    monthly_awards = {}
    for month_key in sorted(history):
        awards = calculate_awards(month_key, history, members)
        if not awards:
            continue
        if month_key == "2025-11":
            awards["ROM"] = None
        monthly_awards[month_key] = awards
    save_monthly_awards(club_id, monthly_awards)
    return len(monthly_awards)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--club-id", type=int, required=True)
    arguments = parser.parse_args()
    total = rebuild_monthly_awards(arguments.club_id)
    print(f"Generated awards for {total} months.")
