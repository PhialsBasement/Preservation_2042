#!/usr/bin/env python3
"""Start the Battlefield 2042 game services."""
import argparse
import builtins
import os
import time
from pathlib import Path

from server import paths
from server import title as titles
from server.app import GameServices, ServerConfig

_print = builtins.print


def _stamped(*args, **kwargs):
    """Every line carries the wall clock, to line up with the game."""
    now = time.time()
    _print(time.strftime("%H:%M:%S", time.localtime(now))
           + f".{int(now * 1000) % 1000:03d}", *args, **kwargs)


builtins.print = _stamped
from server.http1 import ServiceConfig, endpoint_ports

ROOT = Path(__file__).resolve().parent
# stands for "the chosen title's own file"
TITLE_DEFAULT = object()


def advertised_host(url: str) -> str:
    """The bare host of the advertised URL, port and scheme gone."""
    rest = url.partition("://")[2] or url
    host = rest.partition("/")[0]
    if host.startswith("["):
        return host.partition("]")[0].lstrip("[")
    return host.partition(":")[0] or "127.0.0.1"


def main():
    parser = argparse.ArgumentParser(description="Battlefield game services")
    parser.set_defaults(title=titles.KINGSTON.key)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--https-port", type=int, default=443)
    parser.add_argument("--blaze-port", type=int, default=10040)
    parser.add_argument("--redirector-port", type=int, default=44325)
    parser.add_argument("--schema", type=Path, default=None,
                        help="the Blaze TDF schema dumped from the "
                             "client. defaults to $BF2042_SCHEMA, else "
                             "data/blaze_tdf_schema.txt, else the "
                             "artifacts folder")
    parser.add_argument("--cert", type=Path, default=ROOT / "data/server.crt")
    parser.add_argument("--key", type=Path, default=ROOT / "data/server.key")
    parser.add_argument("--advertise", default="https://127.0.0.1",
                        help="base URL handed to the client in its config")
    parser.add_argument("--content", type=Path, default=TITLE_DEFAULT,
                        help="preserved content archive")
    parser.add_argument("--game-server", default="",
                        help="address of a Frostbite game server as "
                             "HOST:PORT. matches are then dedicated and "
                             "point at it. with none they are peer "
                             "hosted by the joining client")
    parser.add_argument("--server-list", default="",
                        help="comma separated hosts to probe when a "
                             "match is requested, each HOST or "
                             "HOST:PROBEPORT. whoever answers hosts "
                             "the match, and with silence the joining "
                             "client hosts it itself")
    parser.add_argument("--probe-port", type=int, default=25199,
                        help="port the announcer answers on")
    parser.add_argument("--probe-timeout", type=float, default=1.5,
                        help="seconds to wait for announcers")
    parser.add_argument("--self-host", default=True,
                        action=argparse.BooleanOptionalAction,
                        help="when no candidate answers, stand a "
                             "server up in the local client and "
                             "point the match at it. on by default; "
                             "--no-self-host lets the client host "
                             "the match itself instead")
    parser.add_argument("--self-host-level", default="MP_Discarded")
    parser.add_argument("--self-host-mode", default="Breakthrough0")
    parser.add_argument("--self-host-bots", type=int, default=16,
                        help="bots per team on a self hosted match")
    parser.add_argument("--self-host-proxies", type=int, default=16,
                        help="proxy players seated to start the round, "
                             "then dropped. only proxies satisfy the "
                             "round's player count gate")
    parser.add_argument("--repl-port", type=int, default=9999,
                        help="the local game's REPL, for self hosting")
    parser.add_argument("--players", type=Path, default=TITLE_DEFAULT,
                        help="where the account to seat pairing is "
                             "kept between runs. edit a name there to "
                             "rename a player for good")
    parser.add_argument("--careers", type=Path, default=TITLE_DEFAULT,
                        help="where each player's progression is kept "
                             "between runs, one file per persona")
    parser.add_argument("--no-careers", dest="careers",
                        action="store_const", const=None,
                        help="keep no progression: every launch is a "
                             "new career")
    parser.add_argument("--game-dir", type=Path, default=None,
                        help="the game install this server and the "
                             "dedicated server copy share, where the "
                             "reset recipe is written. defaults to "
                             "$BF2042_GAME_DIR")
    parser.add_argument("--bans", type=Path, default=TITLE_DEFAULT,
                        help="where bans are kept between runs")
    parser.add_argument("--no-bans", dest="bans",
                        action="store_const", const=None,
                        help="keep bans only while this process runs")
    parser.add_argument("--rcon-port", type=int, default=0,
                        help="admin port, one command per line. off "
                             "unless a port is named")
    parser.add_argument("--rcon-password", default="",
                        help="secret the admin port asks for. with "
                             "none only loopback is served")
    parser.add_argument("--panel-port", type=int,
                        default=int(os.environ.get("BF2042_PANEL_PORT")
                                    or 8042),
                        help="the web panel, for a browser on a PC or a "
                             "phone. 0 turns it off")
    parser.add_argument("--panel-password",
                        default=os.environ.get("BF2042_PANEL_PASSWORD", ""),
                        help="secret the panel asks for. with none "
                             "only loopback is served")
    parser.add_argument("--host-admin-port", type=int, default=27280,
                        help="the admin port the dedicated server "
                             "listens on, which kicks act through")
    parser.add_argument("--host-admin-password", default="",
                        help="secret that admin port asks for")
    parser.add_argument("--blaze-host", default="",
                        help="address the redirector gives the client "
                             "for Blaze. defaults to the host in "
                             "--advertise, which is what a client on "
                             "another machine has to dial")
    parser.add_argument("--pin-reset", default="",
                        help="MAP MODE every dedicated server reset "
                             "loads, whatever playlist was queued. "
                             "a soft run aid, e.g. MP_Discarded "
                             "Breakthrough")
    parser.add_argument("--pin-arena", type=Path, default=None,
                        help="Arena file every dedicated server reset "
                             "uses, whatever the mode, e.g. "
                             "data/arena/lobby_probe.txt")
    args = parser.parse_args()
    title = titles.use(titles.TITLES[args.title])
    _title_defaults(args, title)
    print(f"title: {title.game} ({title.codename}), Blaze "
          f"{'TLS' if title.blaze_tls else 'plain'}, "
          f"{title.auth} login")

    # the redirector hands this out as where Blaze lives, so it
    # has to be an address the client can reach. taking it from
    # the advertised URL keeps a remote server right by default
    service = ServiceConfig(
        base_url=args.advertise,
        blaze_host=args.blaze_host or advertised_host(args.advertise),
        blaze_port=args.blaze_port,
    )
    # the endpoint map sends the client to these, so answer there
    extra = sorted((endpoint_ports() | set(title.extra_ports))
                   - {443, args.https_port})
    schema = (paths.require(args.schema, "the Blaze TDF schema")
              if args.schema else paths.need_schema())
    config = ServerConfig(
        schema_path=schema,
        cert_path=args.cert,
        key_path=args.key,
        host=args.host,
        service=service,
        content_path=args.content,
        players_path=args.players,
        careers_path=args.careers,
        game_dir=args.game_dir or paths.default_game_dir(),
        https_port=args.https_port,
        blaze_port=args.blaze_port,
        redirector_port=args.redirector_port,
        service_ports=tuple(extra),
        bans_path=args.bans,
        rcon_port=args.rcon_port,
        rcon_password=args.rcon_password,
        panel_port=args.panel_port,
        panel_password=args.panel_password,
    )
    services = GameServices(config)
    services.world.host_admin_port = args.host_admin_port
    services.world.host_admin_password = args.host_admin_password
    print(f"schema: {len(services.schema)} types from {schema}")
    print(f"endpoints: {len(endpoint_ports())} port(s) named by the map, "
          f"listening on {extra or 'the web port alone'}")
    _report_game_dir(services.world.game_dir)
    if args.game_server:
        _use_game_server(services.world, args.game_server)
    if args.server_list:
        _use_server_list(services.world, args.server_list,
                         args.probe_port, args.probe_timeout)
    if args.self_host:
        _use_self_host(services.world, args.self_host_level,
                       args.self_host_mode, args.self_host_bots,
                       args.repl_port, args.self_host_proxies)
    if args.pin_reset:
        parts = args.pin_reset.split()
        if len(parts) != 2:
            parser.error("--pin-reset wants MAP MODE")
        services.world.selfhost = services.world.selfhost or {}
        services.world.selfhost["pin_reset"] = (parts[0], parts[1])
        print(f"dedicated resets pinned to {parts[0]} {parts[1]}")
    if args.pin_arena:
        services.world.pinned_arena = _read_arena(parser, args.pin_arena)
        print(f"arena pinned to {args.pin_arena}")
    services.serve_forever()


def _read_arena(parser, path: Path) -> str:
    """A pinned Arena's hex, refused here if the game could choke."""
    from server.content import arena
    try:
        return arena.load(path).hex()
    except (OSError, ValueError) as error:
        parser.error(f"--pin-arena {path}: {error}")


def _title_defaults(args, title):
    """Keep each game's players, careers and bans apart.

    A path named on the command line wins, and --no-careers or
    --no-bans still mean none.
    """
    for name, leaf in (("players", "players.json"),
                       ("careers", "careers"), ("bans", "bans.json")):
        if getattr(args, name) is TITLE_DEFAULT:
            setattr(args, name, title.state_dir / leaf)
    if args.content is TITLE_DEFAULT:
        args.content = title.content_path


def _report_game_dir(folder):
    """Say at startup whether the shared install is really there.

    A wrong folder is otherwise only noticed when a player presses
    matchmake and the server copy has no recipe to load.
    """
    if folder is None:
        print("game folder: none named")
    elif folder.is_dir():
        print(f"game folder: {folder}")
        return
    else:
        print(f"game folder: {folder}  MISSING")
    print("  no dedicated server reset can be written. pass "
          "--game-dir, or set BF2042_GAME_DIR")


def _use_self_host(world, level: str, mode: str, bots: int, repl_port: int,
                   proxies: int = 16):
    """Become the host when no candidate answers."""
    if world.servers is None:
        from server.model.servers import ServerRegistry
        world.servers = ServerRegistry(candidates=["127.0.0.1"])
        print("matchmaker: self host needs a list, added 127.0.0.1")
    world.selfhost = {"level": level, "mode": mode, "bots": bots,
                      "repl_port": repl_port, "proxies": proxies}
    print(f"self host: {level} {mode}, {bots} bots per team, "
          f"{proxies} proxies to start the round, REPL :{repl_port}")


def _use_server_list(world, listed: str, port: int, timeout: float):
    """Ask these hosts who is alive when a match is requested."""
    from server.model.servers import ServerRegistry
    hosts = [entry.strip() for entry in listed.split(",") if entry.strip()]
    world.servers = ServerRegistry(candidates=hosts, probe_port=port,
                                   timeout=timeout)
    print(f"matchmaker: probing {len(hosts)} host(s) on :{port}, "
          f"{timeout}s. silence means the client hosts")


def _use_game_server(world, address: str):
    """Point matches at a real game server instead of the client."""
    from server.model.game import GameHost, NetworkAddress
    host, _, port = address.partition(":")
    packed = 0
    for part in host.split("."):
        packed = (packed << 8) | int(part)
    world.dedicated = NetworkAddress(external_ip=packed,
                                     external_port=int(port or 0))
    world.dedicated_host = GameHost(player_id=-1, session_id=1,
                                    connection_group=1)
    print(f"game server: {host}:{port}, matches are dedicated")


if __name__ == "__main__":
    main()
