# Settings: finding them, reading them, setting them

How the engine's settings system works in the retail image, how to
get a name in front of it, and which values take effect when.
Addresses are image based, module at `0x140000000`.

Every offset here was read out of the running game or decompiled,
and the parts that are still guesses say so.

## The shape of a settings class

A class is a **record** in the image with its fields described in
the type system:

```
record +0x00   runtime descriptor
       +0x08   first field descriptor, chained through its own +0x08
       +0x18   flags
       +0x20   parent record (usually SystemSettings)
       +0x58   field count
       +0x60   class name
```

Each field knows its own offset **within the live object**, and
that is what `data/settings_layout.txt` records: one line per
class with its record address, then one line per field with its
offset, name and type.

The live object is separate from the record. Do not read values
out of the record, and note that `record+0x50` is **not** the
object base, which cost an evening to learn: for
`GameRenderSettings` that slot sat `0x1c0` past the object.

## Getting the live object

The engine keeps a hash map from record to object, and the getter
is the only supported way in:

```
FUN_1413915f0(manager, recordAddress) -> object
manager = *(uint64*)0x145d65140
```

It is a plain lookup under a lock: bucket by `record % count`,
walk the chain, return `node[1]`.

From the DLL this is safe to call. **Do not call it over the REPL
with `calli`.** Engine calls from the REPL thread take locks the
game thread holds, and that kills the process.

In the DLL:

```c
uint64_t obj = SettingsObjFor(RVA_OF_RECORD);   /* runtime/admin.inc */
```

## Enumerating what exists

`data/settings_layout.txt` is the catalogue: 393 classes, roughly
4770 fields, each with its offset. Find a field by name:

```
grep -n "RoundMinPlayerCount" data/settings_layout.txt
```

and the owning class by walking back to the nearest `class` line.

The console group name is the class name with `Settings` removed:
`MidRoundTeamBalancerSettings` is `MidRoundTeamBalancer`,
`BFServerSettings` is `BFServer`.

## Why most names are missing from the console

Two separate gates, and both had to be solved.

**The registry builder's field test.** `FUN_143010eb0` walks a
class and registers each field only when bit 13 of a ushort at
`+4` of that field's type descriptor is set:

```
143010f45   shr cx, 0xd
143010f49   f6 c1 01     test cl,1     ->  f6 c0 ff  test al,0xff
143010f4c   je  past the registration
```

Patching `0x143010F4A` to `C0 FF` forces it. This is Dev007's
patch, and Kyber carries the same one. The shim applies it at
`DllMain`, before the names register, behind `BF2042_SERVERCMDS=1`.
It took the registry from 102 commands to 663.

**Nothing registers the class at all.** A class reaches the
console only when something calls the registrar for it, and for
the server classes nothing does:

```
FUN_143005940(unused, name, liveObject)
  allocates a 0x68 entry, stores the object at entry+0x58,
  copies the name, then calls
  FUN_143010c80(name, *(object+8), entry, 0)
```

The third argument is the **live instance**, since the console
handler resolves the object through the entry's vtable slot
`0x10`, which is one load of `entry+0x58` (`FUN_1403cd3f0`). The
walk target is that instance's own record at `+8`, so an object
whose `+8` fails to name its record is the wrong object.

`runtime/admin.inc` does this for the classes we care about, on
the game thread, behind `BF2042_REGISTER_SETTINGS=1`, and refuses
to register anything failing the `+8` check.

Two warnings paid for in crashes:

- Registering **must** happen on the game thread. The publish step
  grows a shared vector and frees the old block while the
  dispatcher and the console UI walk it.
- Passing anything other than the live instance makes the handler
  read field offsets off the wrong struct and fault.

## Reading and setting by name

Once registered, through the game's own console:

```
console BFServer.TeamKillCountForKick        -> 6
console BFServer.BreakPreRound               -> false
console LicenseeGame.DisablePreRound false
console AutoPlayer.SquadMembers 3            -> 3
```

Over the REPL, which runs the dispatcher on the game thread:

```
PYTHONPATH=. python3 -u -P -c "
from tools import repl
print(repl.send(['console BFServer.AutoBalance'], port=9998))"
```

A command answers with the value, both when reading and after a
write. Silence means the name is absent, or the field is a string
and empty.

**The console needs a level loaded.** At the menu the game thread
never reaches the dispatch site, so jobs time out and nothing
answers.

## Setting without the console

For anything that has to happen at boot, or on a class nobody
registered, write the field directly once the object exists:

```c
uint64_t obj = SettingsObjFor(RVA_GAMERENDER_REC);   /* 0x5fed6c0 */
*(uint8_t *)(obj + 0x16c) = 0;                       /* Enable */
```

The objects are built after our DLL loads, so a thread waits for
the getter to answer and then writes. `BF2042_NORENDER` and
`BF2042_MIN_PLAYERS` both work this way.

## When a value actually takes effect

This is the part that wastes the most time, so check it first.

**Read once, at construction.** Writing later changes the field
and nothing else:

- the layer inclusion (`GameMode=...`) is consumed when the server
  is constructed, which is why changing it mid session moves
  nothing. The mode of a running server changes by applying it to
  the level setup with `FUN_1425fa7e0(setup, "GameMode=X;...")`
  and then calling `broadcastLoadLevel`.
- `ThreadSettings` is read when the job manager is built.

**Never read at all.** Some fields have no reader anywhere in the
image. Setting them is theatre:

- `BFServerSettings.RoundMinPlayerCount` (+0x118)
- `ServerGameSettings.PlayerCountNeededForMultiplayer` (+0x50)

Both were checked by enumerating every dereference off their
class's cache global. If a value seems inert, that is the check to
run before believing any more of it.

**Not a setting at all.** The job worker pool takes one thread per
set bit of the **process affinity mask** with bit 0 reserved
(`FUN_14274e770`: `mask = affinity & 0xfffffffe`). No settings
field changes it. Narrow the affinity instead.

**Live.** Most gameplay values, including everything the pre round
work touched: `LicenseeGame.DisablePreRound` set to 1 skipped the
pre round wait on a running server immediately.

## Measuring whether a change did anything

Toggle, then measure, then keep or discard. Several plausible
switches turned out to be worth nothing:

| change | before | after |
| --- | --- | --- |
| `GameRenderSettings.Enable` 0 | 477% | 214% |
| affinity narrowed to 4 cpus | 224% | 127% |
| vegetation server simulation off | 214% | 211% |
| particles off | 224% | 222% |

Per process CPU, sampled from procfs over several seconds:

```
python3 -u -P -c "
import os, time
pid='<pid>'
def tot():
    s=0
    for tid in os.listdir('/proc/%s/task' % pid):
        f=open('/proc/%s/task/%s/stat' % (pid, tid)).read()
        p=f[f.rfind(')')+2:].split(); s+=int(p[11])+int(p[12])
    return s
a=tot(); time.sleep(6); b=tot()
print('%.0f%% of a core' % ((b-a)/os.sysconf('SC_CLK_TCK')/6*100))"
```

## The classes currently registered by the DLL

In `HIDDEN_CLASSES` in `dll/runtime/admin.inc`, with the record
RVA and the console group:

```
BFServer LicenseeGame ServerGame SyncedBF AutoPlayer
GameMode BFGameplay EmitterSystem ClothSystem StrandHairSim
Physics Destruction DiceAudio WaterInteract SoldierAnimCulling
Decal SimulationTime Thread
```

Adding another is one line: the record RVA from
`settings_layout.txt` and the group name. The guard skips a class
with no live instance and says so in the log, so a wrong guess
costs a log line.
