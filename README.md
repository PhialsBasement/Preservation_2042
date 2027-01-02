# Play Battlefield 2042 on Linux again

EA's anti-cheat locked Linux out of Battlefield 2042. This runs the game against
your own server instead, with the anti-cheat out of the way: 64 against 64 with
bots, by yourself or with friends. XP, unlocks and stats are saved on your PC.

It also keeps the game playable once EA retires its own servers, and lets you
[script your matches](#script-a-match) and play on [maps of your
own](#mod-the-game). It works [on Windows](#windows) too.

- **Private servers only.** It does nothing for EA's official servers, so keep
  these files out of them.
- **You need your own copy of the game**, on Steam, at **build 26933356**. The
  DLLs are made for that build.
- **There is no anti-cheat.** Whoever runs a server is the one who keeps it fair.
- **Only download it from these places.** This GitHub page,
  [Nexus Mods](https://www.nexusmods.com/battlefield2042/mods/10), or the backup
  on [Radicle](https://radicle.xyz), `rad:z2hWE7bf4e52mhvaRY3EpbfPU5PSD`. Treat
  a copy from anywhere else as malware, above all one with a password or an
  installer. The server has no `.exe`; only the [explorer](#mod-the-game) does.
  Pirated copies of the game get no help here.

This is an unofficial, non-commercial fan project. It is neither affiliated
with nor endorsed by Electronic Arts or DICE, and Battlefield is their
trademark. It contains no game files.

## Set it up on Linux

Played on CachyOS with **GE-Proton11-19**.

> **Only tested on a mid to high end PC so far**, with 8 cores and 16 threads.
> Your PC runs the game and a server full of bots at once, which is heavy on the
> CPU. If the match lags, [lower the bot count](#if-the-server-lags). Weaker PCs
> and the Steam Deck are untested.

Set where your game is, once per terminal:

```bash
# bash or zsh
GAME="$HOME/.local/share/Steam/steamapps/common/Battlefield 2042"
# fish, which CachyOS starts with
set GAME "$HOME/.local/share/Steam/steamapps/common/Battlefield 2042"
```

Use the line for your shell. With the game on another drive, the path starts at
that drive's Steam library.

**1. Get the files**

```bash
git clone https://github.com/PhialsBasement/Preservation_2042
cd Preservation_2042
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

It needs Python 3 and `openssl`. The
[releases page](https://github.com/PhialsBasement/Preservation_2042/releases)
has the same files as a zip, to use in place of the first two lines.

**2. Put them next to the game**

```bash
cp dll/dinput8.dll dll/bf2042_repl.dll "$GAME/"
cp dll/bf2042-hosting.cfg "$GAME/bf2042.cfg"
```

Open `bf2042.cfg` in the game folder and change `BF2042_USERNAME` to your name.

**3. Start the game without the anti-cheat**

Steam starts EA's anti-cheat launcher, which stops the game on Linux. Keep a
backup of it and put a copy of the game's own exe in its place:

```bash
cp -n "$GAME/EAAntiCheat.GameServiceLauncher.exe" "$GAME/EAAntiCheat.GameServiceLauncher.exe.backup"
cp "$GAME/BF2042.exe" "$GAME/EAAntiCheat.GameServiceLauncher.exe"
```

A game update or Steam's file check puts the original back. Do this again if the
anti-cheat window returns.

**Close other EA games first**, Battlefield 6 above all. While EA's anti-cheat
runs, `dinput8.dll` closes the game at once and says so in
`bf2042_redirect.log`. It looks only when the game starts, so don't open them
while you play either. Before you play on EA's own servers, [go back to
normal](#go-back-to-normal).

**4. Set up Steam**

In the game's **Properties**, pick GE-Proton under **Compatibility**, and put
this under **Launch Options**:

```
WINEDLLOVERRIDES="dinput8=n,b" %command%
```

**5. Play**

```bash
sudo .venv/bin/python run.py --host 0.0.0.0 --advertise https://127.0.0.1 --game-dir "$GAME"
```

It needs `sudo` for port 443. Leave it running, start the game from Steam, and
pick a playlist from the menu. The first start makes this install's own
certificate. The server starts by itself as a second copy of the game.

**Leave the match to the menu before you close the game.** The server on your PC
closes with it, and it only reports your stats and half finished unlocks when
you leave. XP and finished unlocks are saved as you play.

EA's own licence check still runs, through the EA App that Steam opens. Be
online and signed in there. Its licence lasts about five days, so go online
again if the game stops starting.

### If the server lags

Bots that stutter, shots that land late and players jumping about mean the
server cannot keep up. `bf2042_repl_server.log` in the game folder shows it
every 30 seconds:

```
native: 1351 frames in 30021 ms
```

About 1350 is full speed. If it stays well below that during a match, use fewer
bots. Open the match's file in `data/arena`, and halve these two:

```
MaxPlayerCount_PerTeam = 32
SpawnBalancing_Warfare_MaxBackfillAICount = 64
```

The first is how many players and bots each team has, so it limits friends too.
The second is how many bots the match may add in all.

| Playlist | File |
| --- | --- |
| Conquest, 128 players | `conquest.txt` |
| Conquest, 64 players | `conquestsmall.txt` |
| Breakthrough | `breakthroughpvevp.txt` |
| Rush | `rush.txt` |

The next match uses it, with no restart. Go lower again if it still lags.

### Join a friend

On the PC that hosts, use its address in place of `127.0.0.1` after
`--advertise`. On yours, do steps 1 to 4, skip step 5, and set these in
`bf2042.cfg`:

```ini
BF2042_REDIRECT=192.168.1.50
BF2042_USERNAME=YourName
BF2042_DEDICATED_BLAZE=0
```

### If EA updates the game

The DLLs only fit **build 26933356**, so a newer build has to go back to it. In
the game's **Properties**, under **Updates**, pick the option that updates only
when you launch the game. That gives you time to do this first.

This checks which exe you have:

```bash
sha256sum "$GAME/BF2042.exe"
# build 26933356 gives:
# 2e2997b27fc8ef896ade1a06211a49a0f5f003148e960f7bd63177b6f62697a7
```

**1. Download the old build.** It needs about 111 GB of free space. Open
`steam://open/console` in a browser, and enter these in Steam's console, one
after the other. Each says when it is finished:

```
download_depot 1517290 1517291 1067848716034634617
download_depot 1517290 1517293 4835190072695704673
```

This works for as long as Steam still hands out the old build, so keep a copy if
you have the space.

**2. Copy it over the game.** Close Steam completely first. The console says
where it put the files, which on Linux is normally here:

```bash
cp -r ~/.local/share/Steam/ubuntu12_32/steamapps/content/app_1517290/depot_1517291/. "$GAME/"
cp -r ~/.local/share/Steam/ubuntu12_32/steamapps/content/app_1517290/depot_1517293/. "$GAME/"
```

Run the check above again, then repeat steps 2 and 3 of the setup.

**3. Tell Steam it is up to date.** If Steam had already installed the update,
it believes that anyway, and you are done. If the update was still waiting, keep
Steam closed and open `appmanifest_1517290.acf`, two folders above the game.
Save a copy of it, then change:

- `StateFlags` to `4`, which means fully installed
- `buildid` and `TargetBuildID` to the **new** build's number
- each `manifest` under `InstalledDepots` to the **new** build's number for that
  depot

[SteamDB](https://steamdb.info/app/1517290/depots/) lists the new numbers. Leave
the file writable: Steam has to write to it to start the game.

Steam now takes the old files for the new build. Avoid **Verify integrity of
game files**, which would download the update again. The next update after that
needs the same edit.

### Go back to normal

```bash
rm "$GAME/dinput8.dll" "$GAME/bf2042_repl.dll" "$GAME/bf2042.cfg"
```

Then clear the launch options and let Steam verify the game's files.

### If something goes wrong

- **"Unable to connect to the EA servers":** the backend is stopped, or
  `BF2042_REDIRECT` names the wrong address.
- **The game talks to EA instead of your server:** the launch option from step 4
  is missing, so the DLL never loads.
- **The menu works and matches never start:** `--game-dir` has to be the folder
  the game runs from.
- `bf2042_redirect.log` and `bf2042_repl_server.log` in the game folder say what
  the game and its server are doing. The `2042cap-*.bin` files there are
  recordings of a session, safe to delete.

- **A match stays black or never starts:** `BF2042_REDIRECT` has to fit the
  `--advertise` address. It is `1` for `https://127.0.0.1`, and otherwise the
  same address, such as `192.168.1.50`.
- **The first match on a map takes a while:** the server loads the map when you
  queue, which can take around 40 seconds.

### Windows

Windows uses the same files and the same steps, without step 4. Copy the files
in the Explorer, and start the server without `sudo`, with
`.venv\Scripts\python` in place of `.venv/bin/python`. Keep the copy of `BF2042.exe` from step 3: the game also needs it
there to close EA's splash. Don't uninstall EA's anti-cheat.

It has only been tried on Windows 10 with the Steam version. The EA App version
should work the same way, but nobody has confirmed it yet.

## Host matches

Matches run on a second copy of the game, which the DLLs in `dll/` turn into a
dedicated server. `bf2042-hosting.cfg` has these lines, which start it without a
screen and without a game client:

```ini
BF2042_HEADLESS=1
BF2042_NATIVE_SERVER=1
BF2042_JOBTHREADS=8
BF2042_ADMIN_PORT=27280
```

`BF2042_JOBTHREADS` is how many CPU threads the server gets, taken as whole
cores. The player's own game gets the rest. On an 8 core, 16 thread machine
120 bots held the full 45 ticks a second on 8 threads, and 34 to 39 on 4.
See [`dll/README.md`](dll/README.md) for how it works.

To change the map or mode of a running match, players included:

```
python3 -m tools.rcon --port 27280 'level MP_Boulder'
python3 -m tools.rcon --port 27280 'level MP_Boulder Conquest'
python3 -m tools.rcon --port 27280 'level MP_Boulder Conquest conquestsmall'
```

The same mode keeps its Arena, a new mode gets its own, and a third word names
one. Players already in the match keep the Arena they joined with, so only the
server has the new one until they rejoin.

## Change a match's rules

The rules of a match are its Arena: a text file in `data/arena`, one setting to
a line. A file named after the playlist wins, then one named after the mode.

```
# Rush, 32 a side
SpawnBalancing_MaxHumanCount = 64
MaxPlayerCount_PerTeam = 32
FactionID_PerTeam = 0, 1: 753847964, 2: -1345154873
DiceAI_AllowMixedSquads = true
```

A per team setting is the value for every team, then any team that differs.
Edit a file and the next match uses it, with no restart. A mistake is reported
with its line, and the file is left out until it is fixed.

```
python3 -m tools.build_arena                 check every file
python3 -m tools.build_arena --find squad    settings by name
python3 -m tools.build_arena --decode HEX    captured bytes as text
```

An Arena replaces the one before it, so it has to carry every setting the match
needs. The format is described in `server/content/arena.py`.

## Script a match

A match can run a script of yours on the match server, in TypeScript or Lua,
with the actions of the game's own Portal:

```ts
export const OnPlayerDied: mod.events.OnPlayerDied = (player, killer) => {
    mod.ShowNotificationMessage(mod.Message("{} got you", killer), player);
};
```

It can react to kills, captured flags and deploys, move, heal, arm or kill
players, change their class and team, set scores and tickets, hand over flags and
show messages.

| Where | What it needs |
| --- | --- |
| Portal modes | nothing more |
| Conquest and Breakthrough on the game's maps | a mod from `bf2042-scripting` |
| A map of your own | `"scripts": true` in its plan |

Everyone who plays needs the same mod or map as the server. Scripts are new: they
have been played in Conquest on Orbital and in Breakthrough on a map of our own,
with one player and bots. [How to write one](scripting/README.md).

## Use the web panel

![The panel in a browser: tickets, bots and players of both teams, and the rule sets of the picked server](docs/panel.jpg)

The backend serves a panel for a browser on a PC or a phone, at
`http://localhost:8042`. It shows the match as it is right now, and does what
the admin commands do: maps, bots, tickets, kicks and bans, and a console for
the rest. How many tickets are left shows with a game server whose admin port
knows `score`.

One backend can have several game servers, so the panel has two sections.
**This server** is about the one you picked, and what you change there touches
no other:

- **Map.** Load one now, or pick the map and mode of the next match before
  anybody joins.
- **Players.** Move somebody to the other team in the middle of a match. A side
  you pick is kept in later matches on that server.
- **Players against bots, and rule sets.** Everybody on one side and a full team
  of bots on the other, or fewer, and ready made rules such as Hardcore.

**Global** is for all of them:

- **Defaults.** Players against bots and the rule sets once more. A server uses
  these until it has a setting of its own. The panel says which of the two it
  is, and has a button for going back to the default.
- **Rules files.** An editor for the files in `data/arena`. Edits are kept with
  the careers, so an update leaves them alone.
- **Matches.** Every match played here: the map, how long it took, who won, the
  tickets from start to end, and each player's experience and numbers. The last
  300 are kept.
- **Profiles.** What a player has done so far, and buttons to unlock everything,
  set the level, repair, reset, restore or delete. Every change keeps a copy of
  the profile first.
- **Bans**, on one server or on all.

A match keeps the rules it was started with. A change counts from the next one,
or once you reload the map. Defaults and a server's own settings last until the
backend stops, also when the game server restarts in between.

The console and RCON do the same. A server goes by its name or match id here,
and can be left out when there is only one or you used `select`:

```
versus kin-server-blaze 1 full 2    players on team 1 there, a full team of bots
versus kin-server-blaze default     back to the global setting
versus global off                   the setting of every server without its own
presets global hardcore storm       rule sets, in the same way
nextmatch kin-server-blaze MP_Orbital Rush
team kin-server-blaze Nick 2        for later. in a match, `team Nick 2` will do
```

Without a password it only answers on the machine the backend runs on. To open
it from a phone or another PC, set one with `--panel-password` or
`BF2042_PANEL_PASSWORD`. It travels over plain HTTP, so keep the port off the
internet all the same. `--panel-port 0` turns the panel off.

## Mod the game

![A soldier in a wingsuit gliding over the bay of a city by the sea, on a map made from scratch](docs/own-map.jpg)

*A new map with its own place in the menu, in the real game.*

[bf2042-explorer](https://github.com/PhialsBasement/bf2042-explorer) has four
programs, ready built for Windows and Linux on its
[releases page](https://github.com/PhialsBasement/bf2042-explorer/releases) and
on [Nexus Mods](https://www.nexusmods.com/battlefield2042/mods/11):

| Program | Does |
| --- | --- |
| `bf2042-explorer` | searches the game's archives, shows and exports textures, models and sounds |
| `bf2042-overlays` | installs your mods |
| `bf2042-map` | makes a new map from a plan, with paths for bots |
| `bf2042-scripting` | lets match scripts run in modes of the game's own maps |

### Install a mod

1. Put the mod's folder in `Overlays` in the game folder, next to any others.
2. Close the game and run `bf2042-overlays`.
3. Set `BF2042_MODS=1` in `bf2042.cfg`, which the first mod needs once.
4. Start `run.py` again if the mod has a map. It reads them when it starts, and
   says `content: added maps` with their names.

The game's own files are never changed. To remove a mod, take its folder out of
`Overlays`, or start the folder's name with `_`, and run `bf2042-overlays` again.

New looks are only seen by players who have the mod. A new map is listed in the
menu next to the stock ones, and everyone who plays it needs its mod, the host
included.

### Make your own

[How to make a mod](https://github.com/PhialsBasement/bf2042-explorer#mods) and
[how to make a map](https://github.com/PhialsBasement/bf2042-explorer#making-a-map)
are in the explorer's README. To build the programs yourself you need
[Rust](https://rustup.rs) and a git clone:

```bash
git submodule update --init explorer
cd explorer
cargo run --release
```

## Principle: construct, never replay

Replaying captured bytes reproduces exactly one session, belonging to one
account, on one map, with one roster. The moment anything differs, a byte log is
useless and every field becomes a hand edit at a fixed offset.

So every response is **built from a domain model and serialized**. The persona
name is a field on an object, not an offset into a blob. The capture is ground
truth for tests, never the source of live replies.

## The client talks four surfaces

All four are required. Missing any one of them stops the boot.

| Surface | Carries | Encoding |
| --- | --- | --- |
| HTTP/1.1 over TLS | OAuth token, redirector, client config, legal text, telemetry, assets | JSON and text |
| HTTP/2 | transport for gRPC, HPACK headers | binary frames |
| gRPC | roughly 40 services: identity, config, inventory, rank, stats, store, licenses, quests, seasons, social | protobuf |
| Blaze Fire2 | session, matchmaking, game setup, notifications | TDF (Heat2) |

The redirector on 44325 tells the client where the Blaze server lives, and Blaze
itself runs on 10040.

## One model, four encodings

```
server/model/       persona, session, game, progression   <-- single source of truth
server/tdf/         Heat2 codec, schema driven
server/fire2.py     Blaze frame header, metadata, body
server/blaze/       component and command handlers
server/protobuf/    generic protobuf codec
server/grpc/        gRPC framing and service routing
server/http2/       HTTP/2 frames and HPACK
server/http1/       REST endpoints
tools/              round trip verification against the capture
```

Changing a persona name updates the Blaze login reply, the gRPC identity reply
and the OAuth payload together, because all three read the same object.

## Why only Blaze needs a schema

A TDF union is byte identical to a struct on the wire, so only the declared
member type distinguishes them. An encoder that ignores the schema emits traffic
the client rejects. The type registry is dumped from the running client and
covers 653 classes, 9 unions, 22 bitfields and 100 enums, closing over itself
with no undefined references.

Protobuf needs no descriptors: field number and wire type are on the wire, so a
generic codec supports full editing. This matters because EA's `.proto` files
are not available to us.

## What lives outside the tree

Three things are too large, or too much somebody else's, to commit
here. Nothing hardcodes where they are: each is named by an
environment variable, and `server/paths.py` is the only file that
knows a default.

| Variable | What | Default |
| --- | --- | --- |
| `BF2042_SCHEMA` | the Blaze TDF schema dumped from the client | `data/blaze_tdf_schema.txt`, else the artifacts folder |
| `BF2042_ARTIFACTS` | captures and the decrypted image | `artifacts/` in this tree, ignored by git |
| `BF2042_CAPTURE` | the capture the verifiers read | `$BF2042_ARTIFACTS/2042_deploy_0034.bin` |
| `BF2042_IMAGE` | the decrypted game image | `$BF2042_ARTIFACTS/bf2042_live_image.bin` |
| `BF2042_GAME_DIR` | the install the server copy shares | none: set it, or pass `--game-dir` |

The schema is the only one the server cannot start without, so it
ships here, in `data/blaze_tdf_schema.txt`: 653 classes, 9 unions,
22 bitfields and 100 enums, read out of the client's own registry.
After a game update, dump it again from a fresh image:

```
python3 -m tools.tdfdump --out data/blaze_tdf_schema.txt
```

That dump reproduces the one taken live inside the process byte for
byte, so the file in the repository is evidence rather than a copy
somebody made once.

Addresses are a different matter. The client's image base and every
RVA in the DLL are the same on any machine running this build with
ASLR off, so those stay written down where they are used.

## Where state is kept

```
data/players.json    which account owns which seat, and its name
data/careers/        one file per persona: rank, wallet, kits, stats
data/matches.json    the matches played here, for the web panel
```

A career is loaded at Blaze login, written when it changes, and
written again on the way out, so progression survives a restart.
`--no-careers` turns that off.

## Acceptance test

The same test applies to every layer: decode a captured message, re-encode it,
and compare bytes. Byte identical output proves the encoder can generate valid
traffic, which is what makes editing safe. Anything less is replay wearing a
costume.

Every tool runs as a module from the repository root. Running one by
path puts `tools/` first on `sys.path`, where `tools/types.py` shadows
the standard library and the import dies.

```
python3 -m tools.roundtrip          fire2, TDF and protobuf, byte exact
python3 -m tools.verify_surface     every Blaze command answered
python3 -m tools.verify_dedicated   the dedicated server lifecycle
python3 -m tools.verify_grpc <cap>  47 captured calls, byte exact
python3 -m tools.verify_records     the preserved content archive
python3 -m tools.verify_arenas      the match Arena files
python3 -m tools.verify_sides       changing sides, and players against bots
python3 -m tools.verify_panel       the web panel
python3 -m tools.verify_experiences scripts on their way to the match server
python3 -m tools.verify_own_maps    maps from mods in the menu
```

`roundtrip`, `verify_gamemanager`, `verify_login`, `verify_party` and a few
others compare against captures of EA's servers, which are left out of here.

## Record the game's code

Part of the exe changes while it runs, so one dump holds one moment of it.
`tools/record_code.py` watches a running copy and saves each version of its
code. It slows the server, map loads above all, so leave it off for normal play.

```
sudo python3 -m tools.record_code record --server --wait --save-in FOLDER
python3 -m tools.record_code summary FOLDER/code-DATE
python3 -m tools.record_code image FOLDER/code-DATE --at 30 --out FILE
```

## Status

The client boots to a populated menu, matchmakes, and plays a match on
a dedicated server running as a second copy of the game. Progression is
kept between runs. Breakthrough, Conquest and Rush have been played with bots
on the server that starts without a client, and it takes one match after
another. Match scripts and maps made from scratch have been played there too.
A match played to its natural end on that server is untested, and so
are bots in Portal's Team Deathmatch.

## Licence

[GNU AGPL 3.0](LICENSE). Use it for anything. If you change it and share it, or
let people play on a server that runs your changes, give those people your
source under the same licence.

You may combine the DLLs with Battlefield 2042 itself and share the DLLs, as an
additional permission under section 7. The licence covers this project's own
code. The names and item lists that describe the game belong to their owners.
