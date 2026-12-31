"""Generate a fictional month from the real club command and report logic.

Only provider data, clock, Discord transport and storage boundaries are replaced.
No token, real user, club database, or remote service is used.
"""
import ast
import asyncio
import base64
import calendar
import io
import json
import os
import random
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import discord
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt, ticker
from PIL import Image
from Game.club_policies import week_number_for_day
from app_core.time_utils import data_day_start
from club.quota import week_gain, determine_status
from club.weekly_report import generate_weekly_report
from club.monthly_report import generate_monthly_report
from club.awards import calculate_awards

MONTH = "2026-11"
NAMES = ("Maple", "Kestrel", "Hibiscus", "Pine", "Sparrow", "Clover",
         "Juniper", "Aster", "Finch", "Willow", "Rowan", "Iris")
POLICY = SimpleNamespace(pass_quota=14_000_000, warning_quota=10_000_000,
                         coverage_surcharge=0, consecutive_strikes_to_flag=2,
                         overtime_rank_threshold=None)
MEMBERS = {str(1001+i): {"name": name, "status": "active",
                          "join_date": MONTH if i == 11 else "2026-09"}
           for i, name in enumerate(NAMES)}
MEMBERS["1099"] = {"name": "Birch", "status": "left", "join_date": "2026-08"}
CTX = SimpleNamespace(club_id=1, club_name="Meadow Club", week5_quota_enabled=False)


def make_history():
    rng = random.Random(20261230)
    rows, previous = [], []
    for i, (viewer_id, player) in enumerate(MEMBERS.items()):
        # Deliberately different patterns: leaders, regular members,
        # recovering contributions, late surges and consecutive strikes.
        totals = [25_000_000 + i*2_000_000]
        daily_rate = [2.7, 2.5, 2.3, 1.9, 0.9, 2.1, 1.7, 2.0, 1.2, 2.2, 1.5, 2.3, 0][i]
        for day in range(1, 31):
            rate = daily_rate + (0.7 if i == 10 and day > 14 else 0)
            rate += (0.65 if i == 8 and day > 20 else 0)
            gain = 0 if i == 12 else max(0, int((rate+rng.uniform(-0.8, 0.8))*1e6))
            totals.append(totals[-1]+gain)
        rows.append({"viewer_id":viewer_id, "trainer_name":player["name"], "daily_fans":totals})
        if i != 11:
            previous.append({"viewer_id":viewer_id, "trainer_name":player["name"],
                             "daily_fans":[1_000_000+j*int(daily_rate*900_000) for j in range(32)]})
    return rows, {"members":previous}


class OfflineClub:
    def __init__(self):
        self.rows, self.previous = make_history()
        self.day = 1
        self.captured = []
        self.deliveries = []
        self.current_reports = {}
        self.weekly_reports = {}
        self.data = {}
        self.graphs = {}
        self.channel = SimpleNamespace(id=10, guild=SimpleNamespace(), send=self.send)
        self.ctx = SimpleNamespace(author=SimpleNamespace(id=10), send=self.send)
        source = ROOT / "Discord Bot" / "bot.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        names = {"find_player", "get_player_history", "get_current_quota_week",
                 "get_quota_countdown", "calculate_current_week_gain", "make_progress_bar",
                 "parse_graph_players", "create_member_graph", "quota", "club",
                 "LeaderboardView", "leaderboard", "graph", "post_pending_weekly_reports",
                 "post_pending_monthly_reports", "get_player_name", "get_rank_tier",
                 "set_uma_moe_footer"}
        nodes = [n for n in tree.body if getattr(n, "name", None) in names]
        assert {n.name for n in nodes} == names
        for n in nodes:
            if isinstance(n, ast.AsyncFunctionDef):
                n.decorator_list = []
        self.ns = {
            "discord":discord, "asyncio":asyncio, "calendar":calendar, "datetime":datetime,
            "timedelta":timedelta, "timezone":timezone, "os":os, "tempfile":tempfile,
            "plt":plt, "ticker":ticker, "data_day_start":data_day_start,
            "week_number_for_day":week_number_for_day,
            "effective_data_day":lambda:self.day,
            "effective_data_date":lambda:date(2026,11,self.day),
            "is_bot_channel":lambda _:True,
            "context_for_command":lambda *_a, **_kw:CTX,
            "load_club_members":lambda *_:MEMBERS,
            "get_latest_club_history_data":lambda *_:(MONTH,self.history()),
            "load_club_history":lambda *_:{MONTH:self.history()},
            "resolve_week_policy":lambda *_:POLICY,
            "get_installation_channel":lambda *_:self.channel,
            "load_weekly_reports":lambda *_a, **_kw:self.current_reports,
            "load_monthly_reports":lambda *_a, **_kw:self.current_reports,
            "weekly_period_completed_at":lambda *_:datetime(2026,11,1,tzinfo=timezone.utc),
            "monthly_period_completed_at":lambda *_:datetime(2026,12,1,tzinfo=timezone.utc),
            "claim_report_delivery":lambda *_:"fictional-claim",
            "complete_report_delivery":lambda *_:self.deliveries.append("complete"),
            "release_report_delivery":lambda *_:self.deliveries.append("release"),
            "format_player_mentions":lambda _g, players:"\n".join(p["name"] for p in players),
            "BASE_DIR":str(ROOT/"Discord Bot"),
            # The input is synthetic; don't imply this data was obtained from a provider.
            "UMA_MOE_ATTRIBUTION":"Fictional demo data (normally provided by uma.moe)",
        }
        exec(compile(ast.Module(nodes, type_ignores=[]), str(source), "exec"), self.ns)

    def rank(self):
        return 350 - 6*self.day

    def history(self):
        return {"members":[{**r, "daily_fans":r["daily_fans"][:self.day+1]}
                           for r in self.rows], "circle":{"monthly_rank":self.rank()}}

    async def send(self, *args, **kwargs):
        obj = {"text":args[0] if args else None}
        if "embed" in kwargs:
            obj["embed"] = kwargs["embed"].to_dict()
        if "view" in kwargs:
            obj["view"] = kwargs["view"]
        if "file" in kwargs:
            f = kwargs["file"]
            obj["file"] = f.fp.read()
            f.close()
            # Discord.py restores the file's original close method.
            f.fp.close()
        self.captured.append(obj)
        return SimpleNamespace(id=20)

    async def command(self, name, *args, **kwargs):
        self.captured.clear()
        await self.ns[name](self.ctx, *args, **kwargs)
        assert len(self.captured) == 1, (name,self.captured)
        return self.captured[0]

    async def leaderboard(self):
        result = await self.command("leaderboard")
        view = result["view"]
        expected = sorted([(r["trainer_name"], r["daily_fans"][self.day]-r["daily_fans"][0])
                           for r in self.rows if r["viewer_id"] != "1099"],
                          key=lambda t:t[1], reverse=True)
        assert view.leaderboard_data == expected
        assert view.total_pages() == 2 and view.previous_button.disabled
        edited = []
        async def edit_message(**kwargs):
            edited.append(kwargs["embed"].to_dict())
        async def deny(*args, **kwargs):
            assert kwargs["ephemeral"]
        owner = SimpleNamespace(user=SimpleNamespace(id=10),
                                response=SimpleNamespace(edit_message=edit_message))
        outsider = SimpleNamespace(user=SimpleNamespace(id=999),
                                   response=SimpleNamespace(send_message=deny))
        assert await view.interaction_check(owner)
        assert not await view.interaction_check(outsider)
        await view.next_button.callback(owner)
        assert view.next_button.disabled and view.page == 1
        page2 = edited[-1]
        await view.previous_button.callback(owner)
        assert view.previous_button.disabled and view.page == 0
        assert edited[-1] == result["embed"]
        return [result["embed"], page2]

    async def graph(self, player_text=None):
        r = await self.command("graph", MONTH, player_text=player_text)
        assert r["file"].startswith(b"\x89PNG")
        with Image.open(io.BytesIO(r["file"])) as img:
            img.thumbnail((1100,650))
            out = io.BytesIO()
            img.convert("RGB").save(out, format="WEBP", quality=70)
        return {"embed":r["embed"], "image":base64.b64encode(out.getvalue()).decode("ascii")}

    async def week_report(self, week):
        week_id = f"week{week}"
        results = {}
        for row in self.rows[:-1]:
            gain = week_gain(row["daily_fans"], week)
            results[row["viewer_id"]] = {"name":row["trainer_name"], "fans":gain,
                                          "status":determine_status(gain,POLICY.pass_quota,POLICY.warning_quota)}
        self.weekly_reports[week_id] = results
        report = generate_weekly_report(MONTH, week_id, {MONTH:self.weekly_reports}, {},
                                        MEMBERS, {}, {MONTH:{"rank":self.rank()}}, policy=POLICY)
        assert sum(report[k] for k in ("passes","warnings","strikes")) == len(NAMES)
        self.current_reports = {f"{MONTH}-{week_id}":report}
        self.captured.clear()
        await self.ns["post_pending_weekly_reports"](CTX)
        assert self.deliveries[-1] == "complete" and len(self.captured) == 1
        return self.captured[0]["embed"]

    async def month_report(self):
        # Use end-of-month data and a fictional October history to calculate all awards.
        history = self.history()
        awards = calculate_awards(MONTH, {"2026-10":self.previous,MONTH:history}, MEMBERS)
        report = generate_monthly_report(MONTH,{MONTH:awards},{},MEMBERS,{},
                                         {MONTH:{"rank":self.rank()}},history,
                                         weekly_results={MONTH:self.weekly_reports})
        assert report["club_rank"] == self.rank()
        assert report["awards"]["MVP"]["winner"] == max(self.rows,
                  key=lambda r:r["daily_fans"][-1]-r["daily_fans"][0])["viewer_id"]
        self.current_reports = {MONTH:report}
        self.captured.clear()
        await self.ns["post_pending_monthly_reports"](CTX)
        assert self.deliveries[-1] == "complete" and len(self.captured) == 1
        return self.captured[0]["embed"]

    async def run(self):
        roster = (await self.command("club"))["embed"]
        weeks = {}
        for day in range(1,31):
            self.day = day
            pages = await self.leaderboard()
            quotas = {}
            for i,row in enumerate(self.rows[:-1]):
                r = await self.command("quota",player_name=row["viewer_id"] if i%2 else row["trainer_name"].lower())
                embed = r["embed"]
                if day <= 28:
                    gain = row["daily_fans"][day] - row["daily_fans"][((day-1)//7)*7]
                    assert f"{gain:,}" in embed["fields"][0]["value"]
                else:
                    assert "No active quota" in embed["description"]
                quotas[row["trainer_name"]] = embed
            if day in (7,14,21,28):
                weeks[str(day)] = await self.week_report(day//7)
            if day in (1,7,14,21,28,30):
                self.graphs[str(day)] = await self.graph()
            self.data[str(day)] = {"leaderboard":pages,"quotas":quotas,"rank":self.rank()}
        monthly = await self.month_report()
        individual_graph = await self.graph("Maple 1002")
        assert "Maple, Kestrel" in individual_graph["embed"]["description"]
        assert "not found" in (await self.command("quota",player_name="not-a-member"))["text"]
        assert "Invalid month format" in (await self.command("graph","garbage"))["text"]
        assert "No historical data" in (await self.command("graph","2025-01"))["text"]
        assert "could not be matched" in (await self.command("graph",MONTH,player_text="not-a-member"))["text"]
        assert self.deliveries == ["complete"]*5
        return {"roster":roster,"members":list(NAMES),"days":self.data,
                "weekly":weeks,"monthly":monthly,"graphs":self.graphs,
                "selected_graph":individual_graph}


async def main():
    data = await OfflineClub().run()
    print("Verified 360 quota requests, 30 two-page leaderboards (both buttons and ownership), "
          "7 actual graphs, 4 weekly and 1 monthly reports, roster and invalid inputs.")
    output = Path(__file__).with_name("club_progress_data.json")
    output.write_text(json.dumps(data,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
    print(f"Generated {output.name}: {output.stat().st_size:,} bytes")


if __name__ == "__main__":
    asyncio.run(main())
