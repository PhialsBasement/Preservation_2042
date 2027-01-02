"""The panel's web server.

Plain HTTP on a port of its own, like the rest of the backend, for a
PC or a phone. With a password set every call has to carry it. With
none, only loopback is served, as on the admin port.

A page on some other site must not be able to press these buttons
through the browser of somebody at home. So every call carries a
header another site cannot send, and with no password set the panel
only answers to names that cannot be pointed at it from outside.
"""
import hmac
import ipaddress
import json
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from ..admin import commands, sides
from ..admin.rcon import is_loopback
from ..content import arena
from ..model.picks import rules_for
from . import rules
from .profiles import MAX_BYTES, ProfileError, Profiles
from .state import Watcher, game_folder, link_to, plain_mode

PAGES = Path(__file__).resolve().parent / "pages"
FONTS = Path(__file__).resolve().parent / "fonts"
TYPES = {".html": "text/html; charset=utf-8",
         ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8",
         ".svg": "image/svg+xml", ".png": "image/png",
         ".woff2": "font/woff2",
         ".webmanifest": "application/manifest+json"}
FILES = {"/": PAGES / "index.html"} | {
    f"/{path.name}": path for folder in (PAGES, FONTS)
    for path in folder.glob("*") if path.suffix in TYPES}
HOME_NAMES = (".local", ".lan", ".home", ".internal", ".home.arpa",
              ".localdomain", ".localhost")
POLICY = ("default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
          "base-uri 'none'; form-action 'none'")
ARENA_NAME = re.compile(r"^[a-z0-9_]{1,60}$")
PLACE_NAME = re.compile(r"^[A-Za-z0-9_]{1,60}$")
LONGEST_LINE = 400
# wrong passwords from one address before it has to wait
TRIES, WAIT_SECONDS = 8, 60
SETTINGS_DEFAULT = {"attack": 0, "us": 0}
WATCH_SECONDS = 10


class Refused(Exception):
    """An answer that is not a success, with its HTTP status."""

    def __init__(self, status: int, text: str):
        super().__init__(text)
        self.status = status


class PanelService:
    def __init__(self, world, password: str = "", folder=None):
        self.world = world
        self.password = password or ""
        self.folder = Path(folder) if folder else None
        self.watcher = Watcher(world)
        self.profiles = Profiles(world, folder)
        self.log = deque(maxlen=60)
        self.wrong = {}
        self.http = None
        if self.folder:
            arena.EDITED = self.folder / "panel_arena"
        self.settings = dict(SETTINGS_DEFAULT) | self._kept_settings()

    # ---- running ----

    def start(self, address: str, port: int):
        service = self

        class Handler(_Handler):
            panel = service

        self.http = ThreadingHTTPServer((address, port), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, name="panel",
                         daemon=True).start()
        threading.Thread(target=self._keep_watching, daemon=True).start()

    def stop(self):
        if self.http:
            self.http.shutdown()
            self.http.server_close()
            self.http = None

    def _keep_watching(self):
        """Look at a running match for the history with nobody here."""
        while self.http:
            time.sleep(WATCH_SECONDS)
            for game, session in commands.servers(self.world):
                if game.game_id in self.world.matches.live:
                    self.watcher.now(session.state.persona.name)

    # ---- who may ----

    def admit(self, peer: str, name: str, secret: str):
        """Let a call through, or say why not."""
        if not self.password:
            if not is_loopback(peer):
                raise Refused(403, "No password is set, so the panel only "
                              "answers on the machine it runs on. Set "
                              "BF2042_PANEL_PASSWORD to open it from others.")
            if not home_name(name):
                raise Refused(403, "Under this name the panel only works "
                              "with a password. Use localhost, or set "
                              "BF2042_PANEL_PASSWORD.")
            return
        now = time.monotonic()
        tries = [at for at in self.wrong.get(peer, ())
                 if now - at < WAIT_SECONDS]
        if len(tries) >= TRIES:
            raise Refused(429, "Too many wrong passwords. Try again in a "
                          "minute.")
        if hmac.compare_digest(secret.encode(), self.password.encode()):
            self.wrong.pop(peer, None)
            return
        if secret:
            self.wrong[peer] = tries + [now]
            print(f"panel: {peer} gave a wrong password")
        raise Refused(401, "Wrong password." if secret
                      else "Enter the password.")

    # ---- what it keeps ----

    def _kept_settings(self) -> dict:
        if self.folder is None:
            return {}
        try:
            kept = json.loads((self.folder / "panel.json").read_text())
            return {name: int(kept[name]) for name in SETTINGS_DEFAULT
                    if kept.get(name) in (0, 1, 2)}
        except (OSError, ValueError, AttributeError):
            return {}

    def note(self, peer: str, line: str, said: str):
        self.log.append({"at": int(time.time()), "who": peer, "line": line,
                         "said": said[-4000:]})
        self.watcher.stale()

    # ---- reading ----

    def get_state(self, ask, peer):
        found = dict(self.watcher.now(ask.get("server", "")))
        found["settings"] = self.settings
        found["log"] = list(self.log)
        return found

    def get_catalog(self, ask, peer):
        return {"presets": rules.listed(), "maps": self._own_maps(),
                "rules": [{"name": entry.name, "kind": entry.kind}
                          for entry in sorted(arena.definitions().values(),
                                              key=lambda e: e.name.lower())],
                "commands": [{"usage": entry.usage, "what": entry.summary}
                             for entry in map(commands.COMMANDS.get,
                                              commands.ORDER)]}

    def _own_maps(self) -> list:
        """The maps out of mods, the ones the backend found when it
        started. Each says which stock map it was made from."""
        from tools.selfhost import LEVEL_PATHS
        from ..content.maps import find_maps
        folder = game_folder(self.world)
        return [{"id": own.name, "name": own.title, "like": own.like.lower(),
                 "modes": [plain_mode(mode) for mode in own.modes]}
                for own in (find_maps(folder) if folder else ())
                if own.name in LEVEL_PATHS and PLACE_NAME.match(own.name)]

    def get_arenas(self, ask, peer):
        found = {}
        for folder in (arena.EXTRA, arena.ARENAS, arena.EDITED):
            for path in sorted(folder.glob("*.txt")) if folder else ():
                if ARENA_NAME.match(path.stem):
                    found[path.stem] = {
                        "name": path.stem,
                        "edited": folder == arena.EDITED,
                        "text": path.read_text(encoding="utf-8",
                                               errors="replace")}
        return {"arenas": [found[name] for name in sorted(found)]}

    def get_profiles(self, ask, peer):
        return {"profiles": self.profiles.listed()}

    def get_player(self, ask, peer):
        return self.profiles.numbers(_persona(ask))

    def get_matches(self, ask, peer):
        """Every server's matches, the running ones apart."""
        matches = self.world.matches
        return {"matches": matches.listed(), "running": [
            {**match, "server": commands.server_key(self.world, game)}
            for game, _ in commands.servers(self.world)
            if (match := matches.running(game.game_id)) is not None]}

    def get_match(self, ask, peer):
        found = self.world.matches.one(_persona(ask))
        if found is None:
            raise Refused(404, "That match is not in the history.")
        return found

    def get_bans(self, ask, peer):
        store = getattr(self.world, "bans", None)
        return {"bans": [{"id": str(ban.persona_id), "name": ban.name,
                          "where": ban.where, "server": ban.server,
                          "reason": ban.reason, "at": int(ban.at)}
                         for ban in (store.all() if store else ())]}

    def get_backup(self, ask, peer):
        return self.profiles.read_backup(_persona(ask), ask.get("name", ""))

    # ---- doing ----

    def _picked(self, body):
        """The match of the server that a page is about, or None for
        one that is not signed in yet.

        Nothing is done to another server than the one somebody is
        looking at, so a name that is gone is refused.
        """
        name = str(body.get("server", ""))
        listed = commands.servers(self.world)
        for game, session in listed:
            if session.state.persona.name == name:
                return game
        if name:
            raise Refused(409, f"The server {name} has gone. Pick another "
                          "one.")
        if len(listed) > 1:
            raise Refused(409, "There are several servers. Pick one.")
        return listed[0][0] if listed else None

    def _server(self, body, more: str = ""):
        """The same for what needs one that is signed in."""
        game = self._picked(body)
        if game is None:
            raise Refused(409, "No game server is connected. Start the "
                          "game first." + more)
        return game

    def _scope(self, body) -> tuple:
        """Whose setting it is: None for the default of every server,
        else the match of one; and how a command says so."""
        if body.get("global") is True:
            return None, "global "
        return self._server(body, " Or set it for all of them under "
                            "Global."), ""

    def _set(self, peer, body, command: str, words: str) -> str:
        """One of the settings with a default, through its command."""
        game, scope = self._scope(body)
        if body.get("default") is True:
            words = "default"
        said = self.backend(peer, f"{command} {scope}{words}",
                            commands.server_key(self.world, game))
        if said.startswith("usage"):
            raise Refused(400, said)
        return said

    def backend(self, peer: str, line: str, server: str = "") -> str:
        """One of the backend's own commands."""
        said = commands.run(self.world, line, f"panel@{peer}",
                            {"server": server} if server else {})
        self.note(peer, line, said)
        return said

    def game(self, peer: str, line: str, server: str = "") -> str:
        """One command for the game server itself."""
        link, match, _ = link_to(self.world, server)
        if line.lower().split() == ["bots", "fill"]:
            line = commands.full_bots(self.world, match, ["fill"],
                                      self.watcher.now(server)["mode"])
        try:
            said = link.send(line).strip()
        except OSError as error:
            self.note(peer, line, f"no answer: {error}")
            raise Refused(502, "The game server does not answer. It only "
                          "runs while the game does.") from None
        print(f"  panel: {peer} told the game server {line!r}")
        self.note(peer, line, said)
        return said

    def post_run(self, body, peer):
        line = _line(body.get("line"))
        on_game = body.get("target") == "game"
        server = commands.server_key(
            self.world, self._picked(body)) if on_game \
            else str(body.get("server", ""))
        return {"said": (self.game if on_game else self.backend)(
            peer, line, server)}

    def post_level(self, body, peer):
        """Load a map, with its mode's rules read anew."""
        level, mode = body.get("level", ""), body.get("mode", "")
        if not (PLACE_NAME.match(str(level)) and
                PLACE_NAME.match(str(mode))):
            raise Refused(400, "Pick a map and a mode.")
        game = self._picked(body)
        name = commands.server_key(self.world, game)
        rules_file = self._rules_file(game, mode)
        tell = self.backend if game is not None else self.game
        # one that is not signed in asks for its rules all the same
        with self.world.lock, commands.loading(self.world, None, level):
            said = tell(peer, " ".join(filter(None, (
                "level", level, mode, rules_file))), name)
            if rules_file and "nothing changed" in said:
                # it could not fetch the file; the map still can load
                said += "\n" + tell(peer, f"level {level} {mode}", name)
        ok = "posted" in said or "loading" in said and "already" not in said
        return {"said": said, "ok": ok, "rules": rules_file}

    def post_next(self, body, peer):
        """Pick the map of a server's next match, before anybody is
        in it."""
        level, mode = str(body.get("level", "")), str(body.get("mode", ""))
        if level and not (PLACE_NAME.match(level) and
                          PLACE_NAME.match(mode)):
            raise Refused(400, "Pick a map and a mode.")
        game = self._server(body)
        said = self.backend(peer, f"nextmatch {level} {mode}" if level
                            else "nextmatch off",
                            commands.server_key(self.world, game))
        if "next match:" not in said:
            raise Refused(400, "The server cannot load that map.")
        return {"next": list(game.picks.next_match)}

    def _rules_file(self, game, mode: str) -> str:
        from ..blaze.gamemanager import own_arena_names
        names = []
        if game is not None and \
                plain_mode(game.mode).lower() == mode.lower():
            names = own_arena_names(self.world, game)
        names += [f"{mode.lower()}pvevp", mode.lower()]
        return next((name for name in names if ARENA_NAME.match(name)
                     and arena.find(name)), "")

    def post_versus(self, body, peer):
        words = ["off"]
        if body.get("on"):
            words = [str(_whole(body, "side", 1, 2)),
                     str(_whole(body, "bots", 0, 64) or "full"),
                     str(_whole(body, "players", 1, 64))]
            if body.get("pve"):
                words.append("pve")
        return {"said": self._set(peer, body, "versus", " ".join(words))}

    def post_presets(self, body, peer):
        try:
            picked = list(rules.chosen([str(name) for name
                                        in body.get("names", ())]))
        except (ValueError, TypeError) as error:
            raise Refused(400, str(error)) from None
        said = self._set(peer, body, "presets", " ".join(picked) or "off")
        found = rules_for(self.world, self._scope(body)[0])["presets"]
        if found != picked and not body.get("default"):
            raise Refused(400, said)
        return {"presets": found}

    def post_team(self, body, peer):
        side = str(body.get("side", ""))
        game = self._server(body)
        said = self.backend(
            peer, f"team {game.game_id} {_persona(body)} "
                  f"{side if side != '0' else 'auto'}")
        self.watcher.stale()
        if said == sides.OLD_DLL:
            raise Refused(409, "The game folder has a bf2042_repl.dll from "
                          "before this command. Copy the new one there and "
                          "restart the game.")
        return {"said": said, "moved": bool(sides.MOVED.search(said))}

    def post_settings(self, body, peer):
        for name in SETTINGS_DEFAULT:
            if name in body:
                self.settings[name] = _whole(body, name, 0, 2)
        if self.folder:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self.folder / "panel.json.tmp"
            tmp.write_text(json.dumps(self.settings))
            tmp.replace(self.folder / "panel.json")
        return {"settings": self.settings}

    def post_arena(self, body, peer):
        """Save an edited copy of a rules file, if the game would
        take it."""
        name, text = str(body.get("name", "")), str(body.get("text", ""))
        if not ARENA_NAME.match(name):
            raise Refused(400, "File name: small letters, digits and _.")
        if arena.EDITED is None:
            raise Refused(409, "The server has no folder to save this in.")
        try:
            arena.encode(text)
        except arena.ArenaError as error:
            raise Refused(400, f"Not saved. {error}") from None
        arena.EDITED.mkdir(parents=True, exist_ok=True)
        tmp = arena.EDITED / f"{name}.tmp"
        tmp.write_text(text.rstrip() + "\n", encoding="utf-8")
        tmp.replace(arena.EDITED / f"{name}.txt")
        self.note(peer, f"rules {name}", "saved")
        return self.get_arenas({}, peer)

    def post_arena_reset(self, body, peer):
        """Drop the edited copy, which brings the original back."""
        name = str(body.get("name", ""))
        if not ARENA_NAME.match(name) or arena.EDITED is None:
            raise Refused(400, "There is no such file.")
        (arena.EDITED / f"{name}.txt").unlink(missing_ok=True)
        self.note(peer, f"rules {name}", "original restored")
        return self.get_arenas({}, peer)

    def post_match(self, body, peer):
        """Take one match out of the history, or all of them."""
        matches = self.world.matches
        if body.get("all") is True:
            gone = matches.clear()
            self.note(peer, "match history", f"cleared, {gone} gone")
        elif not matches.remove(_persona(body)):
            raise Refused(404, "That match is not in the history.")
        matches.save()
        return self.get_matches({}, peer)

    def post_profile(self, body, peer):
        who, action = _persona(body), body.get("action")
        profiles = self.profiles
        if action == "unlock":
            rank = body.get("rank")
            said = profiles.unlock(who, None if rank in (None, "")
                                   else _whole(body, "rank", 1, 1098))
        elif action == "rank":
            said = profiles.set_rank(who, _whole(body, "rank", 1, 1098))
        elif action == "backup":
            said = ("Backup made." if profiles.backup(who) else
                    "The save is damaged, and was put aside as it is.")
        elif action == "restore":
            said = profiles.restore(who, str(body.get("name", "")))
        elif action in ("reset", "repair", "clear_kits", "remove"):
            said = getattr(profiles, action)(who)
        elif action == "import":
            said = profiles.put_back(
                who, json.dumps(body.get("data")).encode())
        else:
            raise Refused(400, "There is no such action.")
        print(f"  panel: {peer} {action} on profile {who}: {said}")
        self.note(peer, f"profile {action} {who}", said)
        return {"said": said} | self.get_profiles({}, peer)


def home_name(name: str) -> bool:
    """A name outside DNS can never make a browser take this panel
    for some other site: an address, or a name only a home has."""
    bare = name.rpartition(":")[0] if re.search(r":\d+$", name) else name
    bare = bare.strip("[]").lower().rstrip(".")
    try:
        ipaddress.ip_address(bare)
        return True
    except ValueError:
        return "." not in bare or bare.endswith(HOME_NAMES)


def _persona(body) -> int:
    text = str(body.get("id", ""))
    if not (text.isascii() and text.isdigit()) or len(text) > 20:
        raise Refused(400, "It is not clear which player you mean.")
    return int(text)


def _whole(body, name: str, low: int, high: int) -> int:
    try:
        value = int(body.get(name))
    except (TypeError, ValueError):
        value = low - 1
    if not low <= value <= high:
        raise Refused(400, f"The value has to be from {low} to {high}.")
    return value


def _line(text) -> str:
    """One command, with nothing in it that could start a second."""
    line = "".join(c if c.isprintable() else " " for c
                   in str(text or "")).strip()
    if not line:
        raise Refused(400, "Enter a command.")
    if len(line.encode()) > LONGEST_LINE:
        raise Refused(400, "The command is too long.")
    return line


class _Handler(BaseHTTPRequestHandler):
    panel = None
    protocol_version = "HTTP/1.1"
    server_version = "bf2042-panel"
    sys_version = ""
    timeout = 30

    def log_message(self, *args):
        """The backend's own log has better things to say."""

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in FILES:
            return self._file(FILES[path])
        if path == "/favicon.ico":
            return self._send(204, b"", "image/png")
        self._call("get", path, {name: values[0] for name, values in
                                 parse_qs(urlsplit(self.path).query).items()})

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BYTES:
            self.close_connection = True
            return self._json(413, {"error": "Too much data."})
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "The data makes no sense."})
        self._call("post", urlsplit(self.path).path, body)

    def _call(self, verb: str, path: str, asked: dict):
        peer = self.client_address[0]
        name = path.removeprefix("/api/").replace("/", "_")
        call = getattr(self.panel, f"{verb}_{name}", None) \
            if path.startswith("/api/") and name.isidentifier() else None
        if call is None:
            return self._json(404, {"error": "There is no such page."})
        try:
            if self.headers.get("X-Panel") != "1":
                raise Refused(403, "This call does not come from the panel.")
            self.panel.admit(peer, self.headers.get("Host", ""), unquote(
                self.headers.get("X-Panel-Password", "")))
            found = call(asked, peer)
        except Refused as error:
            return self._json(error.status, {"error": str(error)})
        except ProfileError as error:
            return self._json(409, {"error": str(error)})
        except Exception as error:
            print(f"panel: {path} failed: "
                  f"{error.__class__.__name__}: {error}", flush=True)
            return self._json(500, {"error": "Something went wrong. The "
                                    "backend's log has the details."})
        if isinstance(found, bytes):
            return self._send(200, found, "application/json")
        self._json(200, found)

    def _file(self, path: Path):
        try:
            self._send(200, path.read_bytes(), TYPES[path.suffix],
                       keep=path.suffix == ".woff2")
        except OSError:
            self._send(404, b"", "text/plain")

    def _json(self, status: int, value):
        self._send(status, json.dumps(value).encode(),
                   "application/json; charset=utf-8")

    def _send(self, status: int, body: bytes, kind: str, keep=False):
        try:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "max-age=604800" if keep
                             else "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", POLICY)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            # the browser went away mid answer
            self.close_connection = True
