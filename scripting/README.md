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

That writes `data/experiences/<name>/script.lua` and `texts.json`. Start it by
name in a Portal mode:

```sh
python3 -m tools.rcon --port 27280 'level MP_Orbital ModBuilderCustom0 launch'
```

One named after a playlist or mode, such as `modbuildercustom`, starts by
itself. `script reload` runs a newly built script in the match that is on.

## Check what works

`selftest` runs the game's actions on bots and logs which ones changed something:

```sh
python3 -m tools.rcon --port 27280 'level MP_Orbital Conquest0 selftest'
```

The results are in `bf2042_repl_server.log` in the game folder, as `script: check`.

## Good to know

- Players only see texts that are in the script as a whole, since their game is
  sent the list before the match. Use `mod.Message("Kills: {}", kills)` for what
  changes. New texts show from the next level on.
- A script that keeps the server busy for more than 250 ms is stopped.
- Scripts cannot reach files. Normal modes need the `scripting` mod on the map.

## How it travels

The backend puts an experience in the Arena, the message a match's settings come
in. The texts are where EA sent a mode's rules, for every player. The script is
behind them for the match server alone, whose DLL runs it with LuaJIT.

`python3 -m tools.script_types` writes the types again from a running match.
