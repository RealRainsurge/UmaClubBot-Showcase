"""Explore the actual club quota and weekly reporting code with fictional data.

No Discord client, database, network or real club account is used.
Run from repository root: python docs/demo/club_report_demo.py
"""
import argparse
import ast
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import discord
from club.quota import determine_status, week_gain
from club.weekly_report import generate_weekly_report

MONTH, WEEK = "2026-11", "week2"
# Each row contains fictional gains for the previous and current week.
MEMBERS = [
    ("1001", "Maple", 17_800_000, 19_400_000),
    ("1002", "Kestrel", 16_500_000, 17_600_000),
    ("1003", "Hibiscus", 14_200_000, 15_250_000),
    ("1004", "Pine", 13_500_000, 10_800_000),
    ("1005", "Sparrow", 11_000_000, 7_200_000),
    ("1006", "Clover", 14_400_000, 14_700_000),
]
PRESETS = [
    ("Casual club", 10_000_000, 7_000_000),
    ("Standard club", 14_000_000, 10_000_000),
    ("Competitive club", 18_000_000, 15_000_000),
    ("Warning zone disabled", 14_000_000, 14_000_000),
]


def daily_history(week_one, week_two):
    baseline = 500_000
    return (
        [baseline + week_one * day // 7 for day in range(8)]
        + [baseline + week_one + week_two * day // 7 for day in range(1, 8)]
    )


def build_report(pass_quota, warning_quota):
    if pass_quota <= 0 or not 0 <= warning_quota <= pass_quota:
        raise ValueError("Pass quota must be positive; warning quota must be between zero and pass quota.")
    weekly_results = {"week1": {}, "week2": {}}
    member_rows = []
    for member_id, name, previous, current in MEMBERS:
        history = daily_history(previous, current)
        actual_previous = week_gain(history, 1)
        actual_current = week_gain(history, 2)
        assert (actual_previous, actual_current) == (previous, current)
        prev_status = determine_status(actual_previous, pass_quota, warning_quota)
        status = determine_status(actual_current, pass_quota, warning_quota)
        weekly_results["week1"][member_id] = {
            "name": name, "fans": actual_previous, "status": prev_status,
        }
        weekly_results["week2"][member_id] = {
            "name": name, "fans": actual_current, "status": status,
        }
        member_rows.append({"name": name, "previous": actual_previous,
                            "current": actual_current, "previous_status": prev_status,
                            "status": status})
    policy = SimpleNamespace(
        pass_quota=pass_quota, warning_quota=warning_quota, consecutive_strikes_to_flag=2,
        overtime_rank_threshold=None, coverage_surcharge=0,
    )
    report = generate_weekly_report(MONTH, WEEK, {MONTH: weekly_results}, {}, {}, {},
                                    {MONTH: {"rank": 158}}, policy=policy)
    assert report["passes"] + report["warnings"] + report["strikes"] == len(MEMBERS)
    return report, member_rows


async def report_embed(report):
    # Compile just the isolated report-delivery function, as the tests do.
    # Importing the full bot module would start the real application.
    source = ROOT / "Discord Bot" / "bot.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef)
              and n.name == "post_pending_weekly_reports")
    captures, status = [], []

    async def send(**kwargs):
        captures.append(kwargs["embed"].to_dict())
        return SimpleNamespace(id=20)

    channel = SimpleNamespace(id=10, guild=SimpleNamespace(), send=send)
    ns = {
        "asyncio": asyncio, "discord": discord, "datetime": datetime, "timezone": timezone,
        "get_installation_channel": lambda *_: channel,
        "load_weekly_reports": lambda *_a, **_kw: {f"{MONTH}-{WEEK}": report},
        "weekly_period_completed_at": lambda *_: datetime(2026, 11, 14, tzinfo=timezone.utc),
        "claim_report_delivery": lambda *_: "offline-claim",
        "complete_report_delivery": lambda *_: status.append("complete"),
        "release_report_delivery": lambda *_: status.append("release"),
        "format_player_mentions": lambda _guild, players: "\n".join(p["name"] for p in players),
        "set_uma_moe_footer": lambda embed: embed.set_footer(text="Data provided by uma.moe"),
    }
    exec(compile(ast.Module([fn], type_ignores=[]), str(source), "exec"), ns)
    await ns["post_pending_weekly_reports"](SimpleNamespace(club_id=1))
    assert status == ["complete"] and len(captures) == 1
    return captures[0]


async def sample(name, pass_quota, warning_quota):
    report, members = build_report(pass_quota, warning_quota)
    # Only fictional names, totals and statuses are needed by the browser.
    return {
        "name": name, "pass_quota": pass_quota, "warning_quota": warning_quota,
        "members": members, "counts": {k: report[k] for k in ("passes", "warnings", "strikes")},
        "flagged": [row["name"] for row in report["flagged_players"]],
        "embed": await report_embed(report),
    }


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pass-quota", type=int, default=14_000_000)
    parser.add_argument("--warning-quota", type=int, default=10_000_000)
    parser.add_argument("--generate-presets", action="store_true")
    args = parser.parse_args()

    if args.generate_presets:
        presets = [await sample(*p) for p in PRESETS]
        output = Path(__file__).with_name("club_demo_data.json")
        output.write_text(json.dumps(presets, ensure_ascii=False, indent=2), encoding="utf-8")
        for p in presets:
            print(p["name"], p["counts"], "flagged:", p["flagged"])
        return

    try:
        result = await sample("Custom club", args.pass_quota, args.warning_quota)
    except ValueError as error:
        parser.error(str(error))
    print(f"Pass goal: {args.pass_quota:,} fans | Warning goal: {args.warning_quota:,} fans")
    print(f"{'Member':<12} {'Last week':>14} {'This week':>14} {'Status':>10}")
    for m in result["members"]:
        print(f"{m['name']:<12} {m['previous']:>14,} {m['current']:>14,} {m['status']:>10}")
    print("Weekly report:", result["counts"])
    print("Flagged after consecutive strikes:", ", ".join(result["flagged"]) or "None")


if __name__ == "__main__":
    asyncio.run(main())
