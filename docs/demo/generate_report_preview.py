"""Generate an example weekly club report from the live code paths, offline."""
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
from club.weekly_report import generate_weekly_report


async def main():
    month, week = "2026-11", "week2"
    members = [
        ("1001", "Maple", 19_400_000, "PASS"),
        ("1002", "Kestrel", 17_600_000, "PASS"),
        ("1003", "Hibiscus", 15_250_000, "PASS"),
        ("1004", "Pine", 10_800_000, "WARNING"),
        ("1005", "Sparrow", 7_200_000, "STRIKE"),
        ("1006", "Clover", 14_700_000, "PASS"),
    ]
    results = {member_id: {"name": name, "fans": fans, "status": status}
               for member_id, name, fans, status in members}
    policy = SimpleNamespace(pass_quota=14_000_000, warning_quota=10_000_000,
                             consecutive_strikes_to_flag=2, overtime_rank_threshold=None,
                             coverage_surcharge=0)
    report = generate_weekly_report(month, week, {month: {week: results}}, {}, {}, {},
                                    {month: {"rank": 158}}, policy=policy)
    source = ROOT / "Discord Bot" / "bot.py"
    # Compile just the same report delivery function exercised by regression tests.
    # Do not import bot.py (it starts the actual Discord application).
    tree = ast.parse(source.read_text(encoding="utf-8"))
    fn = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
              and node.name == "post_pending_weekly_reports")
    captures = []
    status = []

    async def send(**kwargs):
        captures.append(kwargs["embed"].to_dict())
        return SimpleNamespace(id=20)

    channel = SimpleNamespace(id=10, guild=SimpleNamespace(), send=send)
    ns = {
        "asyncio": asyncio, "discord": discord, "datetime": datetime, "timezone": timezone,
        "get_installation_channel": lambda *_: channel,
        "load_weekly_reports": lambda *_a, **_kw: {f"{month}-{week}": report},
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
    assert (report["passes"], report["warnings"], report["strikes"]) == (4, 1, 1)
    output = {"synthetic": True, "embed": captures[0], "report": report}
    (Path(__file__).with_name("weekly_report_preview.json")).write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Generated the actual weekly report embed for six fictional members.")


if __name__ == "__main__":
    asyncio.run(main())
