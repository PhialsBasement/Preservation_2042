# Scripting a match

An experience is a folder in `experiences/` with an `index.ts` that exports the
events it wants to hear of. The names and arguments come from the game's own
Portal engine, listed in `types/bf2042.d.ts`.

```ts
export const OnPlayerDied: mod.events.OnPlayerDied = (player, killer) => {
    mod.ShowNotificationMessage(mod.Message("{} got you", killer), player);
};
```

Build once after every change (`npm install` the first time):

```sh
cd scripting && npm run build
```

That writes `data/experiences/<name>/script.lua` and `texts.json`. You can also
write these two by hand, in Lua. Start it by name:

```sh
python3 -m tools.rcon --port 27280 'level MP_Orbital ModBuilderCustom0 launch'
```

One named after a playlist or mode, such as `modbuildercustom`, `conquest` or
`breakthrough`, starts by itself. `script reload` runs a newly built script in the match that is on.

## Examples

`launch` throws everyone who deploys into the air, and is a short one to start
from. The other two check what works.

`selftest` runs the game's actions on bots and logs which ones changed something:

```sh
python3 -m tools.rcon --port 27280 'level MP_Orbital Conquest0 selftest'
```

The results are in `bf2042_repl_server.log` in the game folder, as `script: check`.

`playertest` does it to the first player who deploys, one action at a time, and
says on screen what to look for.

## Good to know

- Players only see texts that are in the script as a whole, since their game is
  sent the list before the match. Use `mod.Message("Kills: {}", kills)` for what
  changes. New texts show from the next level on.
- A script that keeps the server busy for more than 250 ms is stopped.
- Scripts cannot reach files.
- Set scores once the round runs, as the game starts all of them over then.
  Outside of Portal a team's score is its tickets. A player's ranks the squads on
  the scoreboard, which has no column for it.
- Outside of Portal a script cannot end the round or change its time yet, and
  does not know the M-COMs of Rush.

## Outside of Portal

Conquest, Breakthrough and other modes need Portal's engine on the map, and
everyone who plays needs the same files as the server:

- **The game's own maps:** `bf2042-scripting mp_orbital conquestsmall0`, and then
  `bf2042-overlays`. Both are in
  [bf2042-explorer](https://github.com/PhialsBasement/bf2042-explorer/releases).
- **Your own maps:** `"scripts": true` in the plan, and make the map again.

Flags go by the letter of their sector and their number in it, such as
`mod.CapturePoints.B2`.

## How it travels

The backend puts an experience in the Arena, the message a match's settings come
in. The texts are where EA sent a mode's rules, for every player. The script is
behind them for the match server alone, whose DLL runs it with LuaJIT.

`python3 -m tools.script_types` writes the types again from a running match.
