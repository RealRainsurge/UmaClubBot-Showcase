"""Launch an interactive browser exhibition backed by the actual Python race engine.

From any working directory:
    python docs/demo/serve_race.py

The server binds to your own computer (127.0.0.1) on a free port. It has no
Discord connection, accounts, database, external dependencies or persistent game data.
Stop with Ctrl+C. One local demonstration race exists in memory at a time.
"""
import argparse
import json
import secrets
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from play_race import (
    MAX_RACE_DISTANCE, MAX_STAT, MAX_TURNS, MIN_RACE_DISTANCE,
    RACE_DISTANCE_STEP, RACE_DISTANCE_WEIGHTS, STAT_NAMES,
    available_actions, choose_actions, default_profiles, make_race,
    opponent_actions, resolve_turn, validate_team_actions,
)

HERE = Path(__file__).resolve().parent


class Exhibition:
    def __init__(self):
        self.state = None
        self.seed = None

    def start(self, config):
        seed = config.get("seed")
        if type(seed) is not int or not 0 <= seed <= 2**32 - 1:
            raise ValueError("Seed must be an integer from 0 to 4294967295.")
        profiles = config.get("profiles")
        if not isinstance(profiles, list) or any(not isinstance(row, list) for row in profiles):
            raise ValueError("Provide six racer profiles.")
        self.state = make_race(seed, profiles, config.get("surface"), config.get("distance"))
        self.seed = seed
        return self.snapshot()

    def step(self, config):
        if self.state is None:
            raise ValueError("Start a race first.")
        if self.state.completed or self.state.turn_number > MAX_TURNS:
            raise ValueError("Start a new race to continue.")
        if config.get("turn") != self.state.turn_number:
            raise ValueError("That turn has already changed. Refresh the race state.")
        if config.get("auto") is True:
            actions = choose_actions(self.state, automatic=True)
        else:
            raw = config.get("actions")
            if not isinstance(raw, list) or len(raw) != 3:
                raise ValueError("Choose an action for each Azure racer.")
            actions = {}
            pushed = False
            for racer, choice in zip(self.state.teams[1], raw):
                options = available_actions(self.state, racer, pushed)
                if not isinstance(choice, str) or choice not in options:
                    raise ValueError(f"Choose a valid action for {racer.display_name} (only one Push per turn).")
                actions[racer.team_slot] = options[choice]
                pushed = pushed or choice.startswith("p")
            validate_team_actions(self.state, 1, actions)
        resolve_turn(self.state, actions, opponent_actions(self.state))
        return self.snapshot()

    def snapshot(self):
        if self.state is None:
            return {"race": None}
        s = self.state
        c = s.conditions
        return {
            "seed": self.seed, "turn": s.turn_number, "completed": s.completed,
            "limit_reached": s.turn_number > MAX_TURNS and not s.completed,
            "winner": s.winning_uma_name, "winner_team": s.winner_team,
            "surface": c.surface, "distance": c.distance_meters, "category": c.distance_category,
            "venue": c.venue, "events": [event["message"] for event in s.event_log],
            "racers": [{
                "name": r.display_name, "team": r.team_number, "slot": r.team_slot,
                "distance": round(r.position, 1), "stamina": round(r.stamina_remaining, 1),
                "max_stamina": r.stamina_maximum, "finished": r.finished,
                "stunned": r.stunned_turns, "rushed": r.rushed_turns,
                "last_action": r.last_action, "stats": r.build_stats,
                "actions": [
                    {"key": key, "label": ("Run" if key == "r" else "Recover" if key == "s"
                                           else f"Push Coral {key[1:]}")}
                    for key in available_actions(s, r)
                ] if r.team_number == 1 and not s.completed else [],
            } for team in s.teams.values() for r in team],
        }


class LocalDemoServer(HTTPServer):
    def __init__(self, address):
        super().__init__(address, Handler)
        self.exhibition = Exhibition()
        self.session_token = secrets.token_urlsafe(32)
        self.expected_host = f"127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    # Avoid a stalled local connection blocking the single-user demo forever.
    timeout = 5

    def log_message(self, fmt, *args):
        pass

    def send_body(self, status, body, kind):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def write_json(self, status, value):
        self.send_body(status, json.dumps(value, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

    def valid_host(self):
        # Restrict local access and reject DNS-rebinding or cross-origin requests.
        if self.headers.get("Host") != self.server.expected_host:
            self.write_json(HTTPStatus.FORBIDDEN, {"error": "This demo is on localhost only."})
            return False
        return True

    def do_GET(self):
        if not self.valid_host():
            return
        path = urlsplit(self.path).path
        if path == "/":
            self.send_body(HTTPStatus.OK, (HERE / "race-play.html").read_bytes(),
                           "text/html; charset=utf-8")
        elif path == "/api/config":
            self.write_json(HTTPStatus.OK, {
                "token": self.server.session_token, "profiles": default_profiles(),
                "stats": STAT_NAMES, "max_stat": MAX_STAT,
                "distances": list(range(MIN_RACE_DISTANCE, MAX_RACE_DISTANCE + 1, RACE_DISTANCE_STEP)),
                "surfaces": list(RACE_DISTANCE_WEIGHTS), "max_turns": MAX_TURNS,
            })
        elif path == "/api/state":
            self.write_json(HTTPStatus.OK, self.server.exhibition.snapshot())
        else:
            self.write_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    def do_POST(self):
        if not self.valid_host():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16384:
                raise ValueError("Invalid request size.")
            raw_body = self.rfile.read(size)
        except (ValueError, OSError) as error:
            self.write_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            return
        origin = self.headers.get("Origin")
        if (origin is not None and origin != f"http://{self.server.expected_host}"
                or self.headers.get("X-Demo-Token") != self.server.session_token
                or self.headers.get_content_type() != "application/json"):
            self.write_json(HTTPStatus.FORBIDDEN, {"error": "This demo only accepts its own local browser."})
            return
        path = urlsplit(self.path).path
        method = {"/api/start": self.server.exhibition.start,
                  "/api/turn": self.server.exhibition.step}.get(path)
        if method is None:
            self.write_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
            return
        try:
            data = json.loads(raw_body)
            if not isinstance(data, dict):
                raise ValueError("Invalid request.")
            self.write_json(HTTPStatus.OK, method(data))
        except (ValueError, TypeError, KeyError) as error:
            self.write_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", action="store_true", help="print the address instead of opening a browser")
    parser.add_argument("--port", type=int, default=0, help="optional local port (default: free port)")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Port must be 0-65535.")
    with LocalDemoServer(("127.0.0.1", args.port)) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"UmaClubBot browser exhibition: {url}", flush=True)
        print("No accounts or live data. Press Ctrl+C to quit.", flush=True)
        if not args.no_open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Demo closed; no progress was saved.")


if __name__ == "__main__":
    main()
