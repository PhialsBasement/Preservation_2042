# In-process debugger and optional game integration

`make -C dll` still builds `dinput8.dll` and **one** `bf2042_repl.dll`.
The shim loads the latter with `BF2042_REPL=1`. Existing command names,
localhost ports (9999, 9998 for the server copy), capture records, and the
newline / `> ` prompt protocol remain available.

## Launching without the anti-cheat launcher

Both shims skip Skyfall's client-side launch-check call at RVA `0x30d4362`
(`0x1430d4362` in the supported image). The original `E8 99 02 00 00` calls
`0x1430d4600`; it becomes five NOPs. The caller does not use the check's return
value. On any other build the bytes differ and nothing is changed.

Validate the call site against the supported RAM image:

```sh
python3 dll/tests/verify_launch_check.py
```

## Standing in for EA's launcher

EA starts `EAAntiCheat.GameServiceLauncher.exe`, which is replaced by a copy of
`BF2042.exe`, and keeps its splash up until that program has no window left. So
in a process with that name the shims do not run the game. They take over at its
start (RVA `0x12dd1020`), after EA's licence wrapper is done, start the real
`BF2042.exe`, open and close a small window, and wait for the game to exit. On
any other build the bytes differ, and the copy runs as the game.

```sh
python3 dll/tests/verify_launcher.py
```

## Keeping away from EA's anti-cheat

Before changing anything, the shims end their process when
`eaanticheat.gameservice.exe` is running, as it is next to other EA games such
as Battlefield 6, or when they are in EA's own launcher. This only looks when
the game starts, and it is no promise against a ban: remove `dinput8.dll` and
put EA's launcher back before playing on EA's servers.

```sh
python3 dll/tests/verify_guard.py
```

## Logging in without the EA app's code

With `BF2042_REDIRECT` set, a player's game logs in to the private server with a
code the DLL makes up at launch. The game asks the EA app for one twice, for
Blaze and for the gRPC services. Both answers are replaced, so a real EA login
code stays on this machine. EA's licence check is a separate step and is left
alone.

```sh
python3 dll/tests/verify_login_code.py --image /path/to/BF2042_unwrapped.exe
```

## Mods folder

With `BF2042_MODS=1`, a file the game opens for reading under `Data\` is taken
from `Mods\Data\` when one is there, at the same path below it, including files
`Data` does not have. The game's check of its tables' signatures is told to
accept changed ones (RVA `0x2ed6233`); on a version where that code differs,
mods stay off. Nothing in `Data` changes, and every swap is logged in `bf2042_redirect.log` as `mods:`.
Only players who have the mod see it.

The first start with mods on also saves `bf2042_initfs.key` in the game folder. It
opens the game's own startup files for the tools that make mods. It comes from
your copy of the game, so keep it to yourself.

```sh
python3 dll/tests/verify_mods.py
```

## Match scripts

A match can bring a script along, behind its Arena. The DLL takes it off and runs
it with LuaJIT on the server's own frame (`runtime/script.inc`). Actions, values,
events and enums are looked up by name in the game's Portal engine
(`runtime/script_engine.inc`), so none has code of its own. Scores are the
exception outside of Portal, where its engine knows nothing of them: a team's are
its tickets, and a player's the number the mode ranks squads by
(`runtime/player_score.inc`). How to write a script is in
[scripting/README.md](../scripting/README.md).

[LuaJIT](https://luajit.org) (MIT, Copyright (C) 2005-2026 Mike Pall) is built
into `bf2042_repl.dll`, from a submodule:

```sh
git submodule update --init dll/luajit
python3 dll/tests/verify_script.py
```

## Debugger-only session

```ini
BF2042_REPL=1
BF2042_RUNTIME=0
```

This starts the debugger listener and exception handler. It installs no
capture hooks or game patches, opens no capture file, starts no server copy,
and starts no announcer, bot controller, or persistence workers. Explicit
`hook`, `patch`, `hwbp`, and capture commands remain available.

```sh
python3 -m tools.repl 'help'
python3 -m tools.repl 'modules ;; sections ;; threads'
python3 -m tools.repl 'read 145f3e4d8 20'
```

`help` lists debugger commands. `help runtime` also lists the game commands.
Addresses and memory lengths are hexadecimal; hook stolen-byte counts,
register-capture IDs, thread IDs, and object-count limits are decimal.
Preferred-image addresses are still rebased when ASLR moves the game.
`dis` returns bytes for an external disassembler. Hooks and hardware write
watchpoints capture execution; they do not provide a stop/step/continue loop.
`calli` calls on the REPL thread; `call` uses the game-runtime tick.

## Game integration

`BF2042_RUNTIME=1` enables the hosting, automatic capture, certificate,
arena, bot, and persistence modules as before. Their existing switches still
apply. If `BF2042_RUNTIME` is absent, existing redirect, dedicated-server,
server-child, or certificate-bypass configuration enables the runtime for
compatibility. An explicit `BF2042_RUNTIME=0` overrides that fallback.
The two example configuration files enable the runtime explicitly.

Game commands are registered separately and report that the runtime is
unavailable in a debugger-only session. `quit` disconnects the console.
The DLL remains loaded for the process lifetime because running threads and
installed trampolines can retain pointers into it.

## Headless hosting candidate

Set `BF2042_HEADLESS=1` before launching the existing server-only process or
server child. The shim additionally requires `BF2042_SERVER_ONLY=1` or a
`BF2042_SERVER_OF` marker; player instances retain their normal startup.
This opt-in path connects a player, runs native gRPC services, and loads
server-side terrain collision (verified on MP_Cassava, 2026-09-18).

At import time, it disables rendering through the engine's settings branch,
applies the existing `hostlocal noconnect` behavior before the initial menu
connection, and selects the native synthetic window with its creation-message
initializer. Server creation and the existing service/tick bootstrap remain.
It does not switch to the retail native server-init stub. The older delayed
`BF2042_NORENDER` write alone is not this mode.

In headless mode the dedicated bootstrap finds the existing client Hub
through OnlineRoot's native service map, validates the Hub and its initialized
GameManager API/adapter, then copies the configuration into its dedicated Hub.
It proceeds through the existing connect and `TrustedLogin` states without
waiting for a player-login callback. Ordinary startup retains its previous
callback-based discovery. Missing or partially initialized objects are retried
on subsequent ticks; the lookup does not scan the heap or invoke player login.
Headless servers also omit the launch-time player identity claim: their name
is carried by `TrustedLogin`, and an unconsumed player claim would otherwise
be assigned to the next player connecting from the same host.

Before entering the dedicated pool, headless startup initializes the existing
native EADP Hub and gateway, constructs the native Rank RPC service and fresh
native request contexts, and seeds
the server config event with the release config from `server/blaze/handlers.py`.
The Makefile regenerates `runtime/headless_release_config.h` when that backend
config changes; rebuild the DLL to pick up those changes. This path still uses
native gRPC jobs and the configured gateway. Transport construction alone does
not establish successful requests or player admission.

When the first match unloads the startup level, the runtime supplies the native
server shutdown acknowledgment omitted by the parked local client. It requires
the expected client state, completed level load, pending shutdown, and matching
native code before calling the acknowledgment routine. Native teardown then
continues normally.

Terrain needs four more sites. Early Enable=0 leaves a stub terrain system,
skips the ResourceRef system it depends on, and builds client-mode terrain
layers that only stream around render camera views. The shim builds the full
terrain system and ResourceRef, and marks the terrain layers and node flags as
server (S=1), so the server loads every terrain node itself at level load.
See [`headless-terrain-collision.md`](../data/headless-terrain-collision.md).

All ten patch sites must match the supported unpacked code before changes
are written. Failure is recorded in `bf2042_redirect.log`; success records
installation, not proof that hosting completed. The existing
`BF2042_SERVERWINDOW` path is bypassed after successful headless installation.
To restore the previous startup, set `BF2042_HEADLESS=0` and restart.

Validate without launching or installing the game:

```sh
python3 dll/tests/verify_headless.py --image /path/to/BF2042_unwrapped.exe
python3 dll/tests/verify_blaze_discovery.py
python3 dll/tests/verify_blaze_headless.py
python3 dll/tests/verify_eadp_headless.py
python3 dll/tests/verify_headless_config.py
python3 dll/tests/verify_headless_rpc_service.py
python3 dll/tests/verify_rpc_fallback.py
```

This checks the supported PE, compiles the shim with warnings as errors, and
executes the relevant native settings/window routines in an isolated Wine
host. These isolated checks do not replace live hosting verification. The
successful join and service responses are recorded in
[`headless-login-live-trace.md`](../data/headless-login-live-trace.md).
The causal trace is in
[`headless-ui-lifecycle.md`](../data/headless-ui-lifecycle.md).
The discovery checks exercise native tree traversal, object validation,
partially initialized objects, protected memory, and bounded cycle handling.

## Server without a client

`BF2042_NATIVE_SERVER=1`, on top of `BF2042_HEADLESS=1`, starts the server copy
without building a game client. The process boots as usual until the engine is
about to create its client. There the shim swaps two entries of the game's
function table, client init and server tick, for its own. Init brings up the
same modules and the online services, then puts the app on the engine's own
server tick. The runtime DLL creates the match server from that tick.

- Every code site and table entry it relies on is checked first. On any
  mismatch nothing is changed, and `bf2042_redirect.log` says so.
- A later match loads its level into the same server through the engine's
  level message. That was seen working through the admin `level` command, and
  through the pool when a player leaves one match and queues for the next.
- `bf2042_repl_server.log` reports `native: N frames in M ms` every 30
  seconds. 1350 frames is the full 45 ticks a second.
- `joinlocal` needs a client, so leave it alone in this mode.

`BF2042_JOBTHREADS` limits the server to that many CPU threads, both threads of
each core it takes, and moves the player's game to the rest. It limits where
the engine's workers run. The engine still makes as many as before.

`team <player> <1|2>` on the admin port moves a player, or a bot, to the other
team in the middle of a match. It calls the engine's own `setTeam` (`1425D1DB0`)
on the game thread and in the server's context, which is what every new bot goes
through. Writing the number at `+0x68` of a player is not enough: the clients
are sent a copy from `+0x18c`, so the player's own game stays on the old side
and finds nowhere to deploy. A build with other code there refuses the command.

`level <map> [mode] [arena]` on the admin port asks the backend for the new
mode's Arena, applies it before the load, guards it during the load, and
reports the load done once the new level is up. With the backend away, a new
mode is refused and the match is left as it is. The question carries the game
port, since servers on one machine can have different rules.

`score` on the admin port says how many tickets each team has left of what it
began with, and the seconds left in the round. A mode keeps its numbers in
`SyncedInt` and `SyncedFloat` entities (vtables `144A3C988` and `144A3BE48`, the
value at `+0x48`). The game makes each type in one place, so the server gets a
hook there, at RVA `0x23295BB` and `0x23293AB`, which remembers the new entity.
Which number it holds is told by its id from the map files, at
`[entity+0x30]+0x18`:

| Id | Number |
| --- | --- |
| `0x11132D8E` | Conquest: tickets left, a counter for each team. There are four, since the bundles carry two ticket systems. The two that count hang under the same bus as `0x1140C941` |
| `0x11D4B667`, `0x1071966A` | Conquest: what each team began with. They were equal so far, so which is whose is a guess |
| `0x10A1DEF0`, `0x102ABB9A` | Breakthrough: the attackers' tickets, and what they began with |
| `0x11F03D47` | The seconds left, in both |

An entity that is gone has lost its vtable, so each one is checked before it is
read. Other modes answer that there is no score. `score raw` lists every counter
with its id and its value, to find theirs. With other code at the two places
nothing is hooked, and the command says so.

`score <1|2> <left>` gives a team other tickets in the middle of a match, and it
goes on counting from there. In Conquest the number is added to what the flags
cost the team, on its way into the sum. In Breakthrough the tickets are put
right each time the game hands them out, until a sector fills them up again.

```sh
python3 dll/tests/verify_native_server.py --image /path/to/BF2042_unwrapped.exe
python3 dll/tests/verify_cores.py
python3 dll/tests/verify_exit_reason.py
python3 dll/tests/verify_score.py
python3 dll/tests/verify_thread_slots.py --image /path/to/BF2042_unwrapped.exe
python3 dll/tests/verify_arena.py
python3 dll/tests/verify_team.py
```

## Source layout

`bf2042_repl.c` is the **unity build** entry: an ordered list of private
implementation modules, compiled into one translation unit. `.inc` files
contain C implementations, included once. This preserves static linkage and
the shared hook engine without exporting the game's internal state or changing
hand-written trampoline calling conventions. They are not compiled separately.
The Makefile tracks every module and the configuration header as dependencies.

| Area | Responsibility |
| --- | --- |
| `repl/core.inc` | Log, response buffer, image map, readable ranges, parsing |
| `repl/memory.inc`, `symbols.inc`, `findvt.inc`, `tdf.inc` | Inspection, search, patches, symbols and schema extraction |
| `repl/hooks.inc`, `hook_commands.inc` | Inline trampolines, saved registers, restoration |
| `repl/capture.inc`, `capture_commands.inc` | Capture buffer, streaming and explicit capture commands |
| `repl/threads.inc`, `watchpoints.inc` | Thread inspection and exception diagnostics |
| `repl/commands.inc` | Debugger registry, help, adapters and dispatch |
| `repl/transport.inc`, `lifecycle.inc` | TCP sessions and DLL startup |
| `runtime/hosting.inc`, `local_server.inc`, `players.inc`, `host_commands.inc` | Local hosting and player/bot management |
| `runtime/score.inc`, `score_set.inc` | The teams' tickets and the time left, and a command to change the tickets |
| `runtime/script.inc`, `script_engine.inc`, `script_prelude.lua` | Match scripts: LuaJIT, the calls into the game's Portal engine, and what every script starts with |
| `runtime/player_score.inc` | A player's score outside of Portal |
| `runtime/game_thread.inc` | Game-thread jobs and runtime capture observer |
| `runtime/blaze*.inc`, `process.inc`, `announcer.inc` | Dedicated-server lifecycle, child processes and discovery |
| `runtime/arena.inc` | The match Arena: applied on the server copy before a load when the mode has its own, checked again after. Also picks one for an admin's level change |
| `shim/native_server.inc`, `runtime/native_server.inc` | The server start without a client, and creating and reloading its match server |
| `bf2042_cores.h` | Which CPU threads the server takes, shared by both DLLs |
| `runtime/instrumentation.inc`, `certificate.inc` | Automatic game hooks and certificate patch |
| `runtime/gateway*.inc`, `online*.inc`, `services.inc` | Persistence providers and service adaptation |
| `runtime/rpc_*.inc`, `inventory_stream.inc`, `config_events.inc`, `persistence.inc` | RPC construction, lifetime, conversion, queues and events |
| `runtime/startup.inc`, `commands.inc` | Runtime activation and its command registry |

Add a command to its owning implementation and command table; the table supplies
its help entry. Keep automatic game behavior under `RuntimeStart`. Generic
capture calls an optional observer; game tick and outbound-message handling
live in `runtime/game_thread.inc`.

## Validation

```sh
python3 dll/tests/verify.py
```

Requires MinGW and Wine. Compiles with warnings as errors, checks response bounds,
pattern validation, command routing and full 80-byte hook restoration, then loads
the actual DLL into a small test process and checks commands, patch undo, TCP
fragmentation, malformed lines, reconnect and passive startup. Uses a temporary
Wine prefix; it does not launch the game or use an existing Wine session.

These checks do not validate the game-specific RVAs, live hosting, persistence,
or concurrent execution through patched instructions. Those still need a game
session on the supported build. The existing hook relocator handles RIP-relative
LEA instructions only; callers must choose valid whole instructions to steal.
