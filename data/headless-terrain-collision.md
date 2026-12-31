# Headless terrain collision: early Enable=0 stubs the terrain system

2026-09-18. Symptom: on the headless server players stand on static
geometry but fall through terrain immediately (MP_Salem, MP_Orbital).
The non-headless server works. Terrain/TerrainStreaming settings values
match the player exactly, so the settings are ruled out.

## Verified chain

1. Client game init `0x14035e720` reads GameRenderSettings `+0x16c`
   (Enable) and passes a pointer to that byte to every module's
   `+0xa0` hook (decompile; also recorded in `dedicated-trace-render.md`).
   The headless shim forces Enable=0 before this runs; the non-headless
   server writes Enable=0 only later, after construction.
2. Terrain module vtable `0x144eecc30` (factory `0x1431f13b0 ->
   0x150cf1740`, isServer=0 only) has `+0xa0 = 0x1431ff670`. That hook
   does `movzx ecx, byte [rdx]` at `0x1431ff676` and calls, in order,
   `0x150d618c0`, `0x150d5ff30`, `0x150d61370`, `0x150d5eb10`, each with
   the Enable byte (disassembly).
3. `0x150d618c0`: `test cl,cl; jz 0x150d61af6` (disassembly).
   - Enable=1: allocates the 0x4f0 "VisualTerrain" system (name
     `0x144e7a4c8`), vtables `0x144ef48c0`/`0x144ef4918`, registers it
     with the system registry `[0x145744370]` under `0x5b0bdf9f` and
     `0xb8a40747`, stores it in `0x1460e8890`.
   - Enable=0: allocates a stub with vtable `0x144ef4a28` (every slot is
     a no-op, `return 0` or `return 1`), stores it in `0x1460e8890`, and
     skips registration.
   The other three calls (TerrainModification, TerrainShaderParameterBlock,
   TerrainEditing) construct their systems only when Enable=1.
4. **Live, headless server (PID 590623, REPL 9996), read-only:**
   - `[0x1460e8890] = 0x08ba01a0`, vtable `0x144ef4a28`: the stub.
   - `[0x145744f18]`, `[0x145744f20]`, `[0x145744f10]` still point at
     the static placeholders `0x145744f60/68/58` (vtable `0x1448c76d8`):
     TerrainModification, TerrainShaderParameterBlock and TerrainEditing
     were never constructed.

## What the stub removes

Every consumer that goes through `0x1460e8890` gets an empty answer.
Its `+0x50` "current terrain" returns 0 (`0x14035a830`), `+0x10`
(register terrain listener) is a no-op, and `+0x28` (create terrain
instance, full `0x143257c00`) returns a constant 1 and creates
nothing. The full `+0x28` creates a per-terrain slot and, through
system `+0x4d0`, an entity in an ECS world (`0x1431a35e0`); the stub
skips both. The terrain entity constructor `0x1425e2350` registers with
the terrain through these two slots.

The terrain streaming tree loader (`0x1431e37b0`, "TerrainStreamingTree")
and the terrain registry `[0x1460e8bc8]` (module `0x1431d4ba0`, ungated)
still exist. On the server the registry holds one entry.

## Inferred (open)

Server terrain collision comes from terrain data that the full terrain
system produces or drives: tile streaming, prioritization, or the ECS
terrain entity that `PhysicsTerrainUpdaterComponent` ("TerrainSim") or
`ServerTerrainPhysicsComponent` attach to. Both components are ECS types
keyed by hashed GUIDs, so static xrefs stop short of their update
systems. The step from the stub to the missing heightfield is therefore
untraced end to end. It is still the only terrain difference found
between the working and failing launches, and it matches the symptom
exactly: static meshes collide while the terrain heightfield is absent.

## Smallest candidate fix

Let the terrain module see Enable=1 for the system constructor only,
leaving the global Enable=0 (renderer, device and UI stay off):

- `0x1431ff676`: `0f b6 0a` (`movzx ecx, byte [rdx]`) -> `b1 01 90`
  (`mov cl,1; nop`). This affects only the first call (`0x150d618c0`);
  the next three reload the byte from `[rbx]`.
- If deformation or destruction craters also need it, apply the same
  change to the three following `movzx ecx, byte [rbx]` sites
  (`0x1431ff681`, `0x1431ff689`, `0x1431ff691`).

Risk: the full system may reach the null graphics device `0x14604d4b8`
during its own update or instance creation. The inspected render-side
consumers (`0x1421c2150`, `0x1421c9280`, `0x14335cfb0`) belong to the
render path that stays idle headless, but the system's own job update
was left unaudited. Validate in a live headless boot: `[0x1460e8890]`
has vtable `0x144ef48c0`, no fault occurs, and players stand on terrain.

## Follow-up: fault 13 s after boot with the terrain patch deployed

Fault: `c0000005` at `0x1432ef314` (`movzx edx, byte [rsi+1]`, RSI=0),
stack `0x1432ef1b0 <- 0x150fac51d <- 0x1431a0a00 <- 0x1431a7110`. The
server process is gone, so this section is static only.

### Which object crashes

`0x1431a0840(scheduler, world)` rebuilds the ECS system schedule for the
system registry `world = [0x145744370] = 0x1460d1a30` (vtable
`0x144ee7c78`, on the fault stack). At `0x1431a09fb` it calls
`0x1432eb610` (`mov rcx,[rcx]; jmp 0x150fac4c0`) on a graph builder
built by `0x150f99b50`. `0x150fac4c0` calls `0x1432efc10`, which
topologically sorts the graph nodes into `builder+0x18..+0x20`. It then
calls `0x1432ef1b0`, which reads `byte [node+1]` for each sorted entry.
One entry is null.

### Where the null node comes from

- Registry slot `+0x00 = 0x1431acfe0` registers a system with a 32-bit
  ID at `system+0x18` and links it into the list at `world+0x8f0`.
- Slot `+0x20 = 0x1431ace40` calls slot `+0x10 = 0x1431ace60`, which
  appends a dependency record to `world+0xb78`. The record is
  `{+0x18 system, +0x20 its id, +0x28 target system, +0x30 target id}`,
  and the target is looked up by ID in `world+0x8f0`. A missing target
  is stored as 0.
- `0x1431a0840` retries the lookup for records whose target is still 0
  and leaves them 0 when no system has that ID.
- `0x1431a3f90` builds the graph edges from these records by looking up
  each system pointer in its node map. The null target pointer creates a
  null node, the sort emits it, and `0x1432ef1b0` dereferences it.

### Which ID is missing

The full terrain system (`0x150d618c0`, now enabled) registers with ID
`0x5b0bdf9f`, then at `0x150d61ad3..0x150d61adc` calls registry `+0x20`
with target ID **`0xb8a40747`**. A byte search for `47 07 a4 b8` finds
only two sites: that dependency and `0x151775091`, inside the
**ResourceRef** system constructor `0x151774eb0`. The constructor
registers `0xb8a40747` and stores the system in `0x145752ce0`, but only
when its Enable argument is nonzero.

ResourceRef is created by the client render module's `+0xa0` hook
`0x1515aef50` (reached as `0x1435353d0 -> 0x1515aef50`). The hook passes
the Enable byte to about 25 render systems, each through
`movzx ecx, byte [rbx]`. The ResourceRef call is
`0x1515af00d: 0f b6 0b` followed by `0x1515af010: call 0x1436354e0`,
where `0x1436354e0` is `jmp 0x151774eb0`. With early Enable=0 the
ResourceRef system does not exist, so the terrain system's dependency
on `0xb8a40747` resolves to null and the schedule build faults.

The terrain entity constructor `0x1425e2350` also passes
`[0x145752ce0]` (the ResourceRef system) to `0x142e5ba40`, so the
terrain path needs ResourceRef in both places.

ResourceRef is a generic component-store system: 0x4e0 bytes, the same
template as TerrainModification, with vtables `0x144f40540`/`0x144f40580`.
Its storage slot (`0x1436a2d80`) manages component memory only. Its own
registration adds no dependencies, so enabling it creates no new
unresolved edges. The terrain system's init slot (`0x142e00c00`) adds no
further dependencies either.

### Fix

Keep the terrain patch and add one site so ResourceRef is always
constructed, while the global Enable stays 0:

| Image address | RVA | Original | Replacement | Meaning |
| --- | --- | --- | --- | --- |
| `0x1431ff676` | `0x31ff676` | `0f b6 0a` | `b1 01 90` | terrain system: `mov cl,1; nop` (existing) |
| `0x1515af00d` | `0x115af00d` | `0f b6 0b` | `b1 01 90` | ResourceRef system: `mov cl,1; nop` (new) |

The original bytes at `0x1515af00d` are verified in the image
(`0f b6 0b e8 cb 64 08 f2`). The next instruction at `0x1515af015`
reloads the byte from `[rbx]`, so only the ResourceRef constructor sees
1. Add the row to `HEADLESS_PATCHES` in `dll/shim/headless.inc` with the
same verify-then-write handling as the existing sites.

Live check after deployment: `[0x145752ce0]` is nonzero with vtable
`0x144f40540`, `[0x1460e8890]` has vtable `0x144ef48c0`, and the
schedule builds without a fault.

## Round 3: terrain data never streams in headless

Both patches above are live and fault-free, but players still fall
through terrain. The full terrain system existing was only a proxy for
terrain data. The real cause is that no terrain tile ever loads.

Server: PID 610468, REPL 9998, MP_TheWall at loadstate 7, local client
parked in state 6. All live evidence below comes from reads only.
Static references are to the unpacked PE, disassembled with capstone
(Ghidra scripting is disabled).

### Live ground truth: the server has no terrain heights

Objects on the server:
- The terrain registry is `[0x1460e8bc8] = 0x447d40e0`. Its terrain list
  at `+0x60` holds one handle, `0x263197e0` (vtable `0x144eea948`).
- The handle's slot `+0x20` (`0x1431d7580`) returns `data+0xb8`, the
  **TerrainStreaming** runtime `0xaa850890` (vtable `0x144eeb048`). The
  destructor `0x1431dec60` confirms the layout.
- The streamer's layer-handler vector is at `+0x10`. Handler 0 is
  embedded at streamer `+0x1e0`, address `0xaa850a70`, vtable
  `0x144eeac58`. It is the **CPU heightfield layer**, the object that
  gameplay height queries read (`0x140f60180`, `0x14337b890` via
  `0x1431e4610`).

Readings:

| Check | Address | Value |
| --- | --- | --- |
| Quadtree nodes loaded (node `+6` bit `0x20`) | nodes at `[streamer+0xa0]`, count `[streamer+0x70]` = 281 | **0 of 281** (248 with `0x10`, 33 with `0x50`) |
| Load activity since creation | `[streamer+0xcc]` (updates) vs `[streamer+0xf0]` (idle counter, reset by any load) | equal: `0x4e47` and `0x4e47`, then `0x4eaa` and `0x4eaa` about 2 s later. **Zero load activity ever** |
| Priority list ever supplied | `[streamer+0x100]` (set only by the setter) | 0 |
| Heightfield tile table | `[handler0+0xb8] = 0xad29d3a0`, 32×32 entries of 0x18 bytes | **1024 of 1024 tiles** point to one page, `0xaa855238`, with shift 5 |
| Page contents | `0xaa855238`, 2048 u16 read | **all 0** |

Handler 0's geometry is valid: origin (-2048, -2048), `+0x80 = 2.0`
(0.5 m cells), 8192 samples, 32 tiles per row, height scale `+0x2b4`.
Every tile points at the default zero page, so a server-side terrain
height query returns a flat zero field. Static geometry collides because
it comes from mesh physics, not from this layer.

The "terrain collision exists" check is therefore:
- the handler 0 tile table has more than one distinct page pointer and
  shifts below 5;
- nodes with bit `0x20` exist;
- `[streamer+0xf0]` resets.

### Producer chain and the missing link

1. **Streaming update.** `0x1431e8270(streamer)` runs every frame,
   called from the registry updates `0x1431e81b0` and `0x1431e9420`.
   Disassembly: `0x1431e82a5 mov rax,[rcx+0x108]` reads the priority
   list, `0x1431e82ac inc dword [rcx+0xcc]`, and
   `0x1431e82d9 mov [rcx+0x108],0` consumes it. The only way it issues
   node loads (`0x1431e1600`) is from that list. The alternative
   level-load branch needs the resource-request vectors at `0x1460eb8d8`
   and `0x1460eb920`, which are live-empty.
2. **Policy.** The streamer's policy object `[+0x1c8]` is the static
   `0x1460ebc70`. Its slot `+0x38` (`0x1431e8ef0`) returns "no views"
   because the registry view vector at `+0x08..+0x10` is empty (live 0).
3. **The list's only producer.** The setter `0x1431e6b20`
   (`mov [rcx+0x108],rdx; mov eax,[rdx+0x10]; mov [rcx+0x100],eax;
   xor al,al; ret`) has exactly two callers in the whole image. A rel32
   scan of every executable section found them at `0x143222ce3` and
   `0x143222f33`. Both belong to the **render-side terrain instance's
   per-frame update**:
   - it tests `rbx+0xe62/+0xe64`;
   - it drains the modifier queue `rbx+0xeb0` (`0x1431e3e80`);
   - it gets the streamer through `rbx` slot `+0x60`;
   - it calls `0x1431e6b20(streamer, rbx+0x4690)`, the view-prioritized
     list it computes from camera views (`0x143224520(rbx+0x1d0, views)`).
4. **Why the producer is absent.** That render instance is created by
   `0x143210470` (VisualTerrain render instance init), which calls
   `0x14321c290`. That function dereferences the graphics device
   `[0x14604d4b8]` and builds the GPU heightfield atlas
   (`0x150cec1a0`, the `heightfieldAtlas` string), attaching it at
   handler 0 `+0x248` through `0x1431d45b0`.

   **With no renderer the render instance never exists, so no priority
   list is ever produced and no terrain tile is ever requested.** Live,
   handler 0 `+0x248 = 0`, which confirms that init never ran.

Correction to an earlier lead: the 0xc90-byte object from `0x1431de320`
at handle `+0x20` is the **terrain-modifier queue**. Its submit function
`0x1431e13e0` is gated on TerrainSettings `+0x39` ModifiersEnable, and
its capacity is `+0x2c` ModifiersCapacity (5000). It is not the view
prioritizer. Its sequence `+0xc78 = 0` only means no craters have
happened yet.

### Loads are safe without a device

Load completion (`0x1431e37b0`) and load issue (`0x1431e1600`) call the
layer handlers' slots `+0x48`, `+0x50`, `+0x68` and `+0x70`. Handler 2
also runs `+0x40` every frame. On the two GPU layers (handler 1, vtable
`0x144eed0b0`, and handler 2, vtable `0x144ef3298`) every device-touching
slot begins with `cmp [handler+0x14],0; jne` followed by
`cmp qword [0x14604d4b8],0; je`, so it returns early. Verified entries:

- handler 1: `0x143213030`, `0x1432128e0`, `0x1432294c0`
- handler 2: `0x14323f600`, `0x14323ea20`, `0x143254440`

Handler 2's `+0x40` (`0x14326b580`) acts only when its `+0xc8` flag is
set. Only a GPU upload sets it, and uploads are skipped. The CPU layers
(handler 0, handlers 5 and 6) contain no device references
(`0x1431d47b0`, `0x1431d49b0`, `0x1431d4610`).

### Fix: the engine's server terrain configuration (supersedes the list injection)

The engine has a native, view-free terrain load path for servers. The
headless process never enters it because the terrain layers are built
in client configuration.

**Layer S/D flags.** The layer factories copy their own `+0x10` and
`+0x11` into every layer they create, as `+0x14` and `+0x15`
(`0x150cb527f`, `0x150cb7c2f`, `0x150cba5cf`, `0x143217eba`,
`0x143217eff`). Those factory bytes are the terrain module's S/D flags
(app isServer and isDedicated), which `0x1431ff760` forwards to
`0x150d06980(S, D)`:

```
1431ff98b  0f b6 56 11   movzx edx, byte [rsi+0x11]   ; D
1431ff98f  0f b6 4e 10   movzx ecx, byte [rsi+0x10]   ; S
1431ff9a2  e9 ...        jmp 0x1432126b0 -> 0x150d06980
```

This is the only caller of `0x150d06980`, per a rel32 scan of the whole
PE. With S=0 it creates all four layer factories
(`[0x1460e8c88..0x1460e8ca0]`, vtables `0x144eee338/358/378/398`),
including the camera-driven GPU layers. With S=1 it creates only factory
0, the CPU heightfield layer, and leaves the three GPU factories null.

Live: all four factories exist, each with `+0x10 = 0` and `+0x11 = 0`.
The headless server builds its terrain exactly like a player client.

**What S=1 enables** (static, disassembly):
- Layers treat `+0x14` as a server flag: the GPU slots return early,
  and the heightfield layer takes server-side storage paths
  (`0x1431d4922`, `0x1431d8594`, `0x1431daab8`).
- Streamer init `0x1431e5110` checks `0x1431e52c0: cmp byte
  [handler0+0x14],0`. When it is set, it registers the native
  **"TerrainManager"** update job (`0x1431e9420`) with
  `[0x14604e1b0]`+0x50 and sets registry bytes 0 and 1.
- At server level-load finalize `0x14256f820`, with `flag3924=1`
  (live), `[server+0x150]=1` (live, `0x5f04a110`) and registry byte 0
  set, the server calls **`0x1431e7820` → `0x1431e1c40`**. That
  recursively queues every quadtree node that has data.
- The server tick drains that queue through **`0x1431e8f90`**
  (callers `0x142573820`, `0x142577869`), which issues `0x1431e1600`
  for each node and sets `streamer+0xf5` when done.
- No views, no render instance and no priority list are involved.

**Patch.** One site, keeping every existing headless patch:

| Image address | RVA | Original | Replacement | Meaning |
| --- | --- | --- | --- | --- |
| `0x1431ff98f` | `0x31ff98f` | `0f b6 4e 10` | `b1 01 90 90` | forward S=1: `mov cl,1; nop; nop` |

The original bytes are verified in the image and in the live process
(`read 1431ff98b`: `0f b6 56 11 0f b6 4e 10`). D (`+0x11`) is still
forwarded unchanged. The patch must be in place before the terrain
module's `+0x20` callback runs at startup, which the import-time
`HEADLESS_PATCHES` table satisfies.

Expected live change after a fresh headless boot and level load:
- `[0x1460e8c90]`, `[0x1460e8c98]` and `[0x1460e8ca0]` are null;
- the factory at `[0x1460e8c88]` has `+0x10 = 1`;
- registry `[0x1460e8bc8]` byte 0 is 1;
- the streamer's loaded-node count (node `+6` bit `0x20`) rises from 0;
- handler 0's tile table points at pages other than the zero page, with
  shift below 5;
- players stand on terrain.

### Round 4: the S=1 patch hit the wrong factory

The `0x1431ff98f` patch was deployed (PID 625660, MP_IwoJima) and did
not fix terrain:
- the layer factory at `[0x1460e8c88]` has `+0x10 = 1`, and the GPU
  factory slots are null;
- but handler 0 (`0x9e3460b0`) still has `+0x14 = 0`;
- registry bytes 0 and 1 are 0;
- streamer `+0xcc` equals `+0xf0` (`0x190c`), so there were no loads.

**Correction.** Factory `[0x1460e8c88]` (vtable `0x144eee338`, create
`0x143217f50 → 0x150d0c010`) builds a 0x290-byte object with vtable
`0x144eed0b0`. That is the GPU **heightfield-atlas** layer, not the CPU
heightfield layer.

The CPU heightfield layer (0x590 bytes, vtable `0x144eeac58`,
constructor `0x150c98b28`) comes from a second factory set built by
`0x150cd9ca0(cl=S, dl=D)`:

| Global | Factory vtable | Create slot | Product |
| --- | --- | --- | --- |
| `0x1460e8c80` | `0x144eeb158` | `0x1431e2cd0 → 0x150cb7c00` | 0x590-byte CPU heightfield layer, copies `+0x10/+0x11` to `+0x14/+0x15` at `0x150cb7c2f` |
| `0x1460e8ca8` | `0x144eeb178` | `0x1431e2d10 → 0x150cba5a0` | 0x160-byte CPU layer |
| `0x1460e8cb0` | `0x144eeb198` | `0x1431e2c90 → 0x150cb5250` | 0xa0-byte CPU layer |

The same builder also stores S in the global
**`[0x1460e8ba1]`** (`0x150cd9d3b: mov byte [rip-0xabf11a1], sil`).

Its only caller is `0x1431e7e00` (a `jmp` thunk), reached from
`0x150ca0640`. That is the terrain registry module (vtable
`0x144eeacf8`), which exists in both client and server builds:

```
150ca0646  0f b6 51 19   movzx edx, byte [rcx+0x19]   ; D
150ca064a  0f b6 49 18   movzx ecx, byte [rcx+0x18]   ; S
150ca064e  e8 ad 77 54 f2  call 0x1431e7e00 -> 0x150cd9ca0
```

Live: the factory at `[0x1460e8c80] = 0x32866180` has `+0x10 = 0` and
`+0x11 = 0`, and `[0x1460e8ba1] = 0`.

### What S gates on the CPU side

S has two effects on the CPU layers:

1. **Handler 0 `+0x14`.** This is the flag streamer init checks at
   `0x1431e52c0`. When it is set:
   - `*registry = 1` (byte 0);
   - the TerrainManager job is registered only if `[0x14604e1b0]` is
     nonnull. It is null live, so registry byte 1 stays 0 and streamers
     keep updating through `0x1431e81b0`, as they do now.
2. **Node residency.** `0x1431e571b..0x1431e5730` sets node-info byte 0
   to 1 when the node data flag (layer query `+0x48`) is set **and**
   `[0x1460e8ba1] != 0`. `0x1431e1c40` queues only nodes with that byte
   set. Live: node-info byte 0 is 0 on all 205 nodes (`[streamer+0xa8]`,
   stride 0x30), and byte `+0x18` is 1 on 43 of them.

### Baseline chain (non-headless server, S=0 everywhere)

- Handler 0 `+0x14 = 0`, `[0x1460e8ba1] = 0`, and node-info byte 0 is
  0, so the server's load-all path queues nothing.
- The **only** issuer of node loads is the render terrain instance.
  The VisualTerrain render system (with a device) creates it through
  `0x143210470 → 0x14321c290`.
- Every frame, `0x143222cdc..0x143222ce3` passes its view-prioritized
  list `inst+0x4690` to the setter `0x1431e6b20`.
- The streamer update `0x1431e8270` then issues `0x1431e1600` loads
  from that list.
- This chain needs a device and a render instance.

Headless removes the render instance and leaves S=0. Neither producer
exists, so the result is zero loads.

### Fix: the CPU-side S flag

The fix completes the server configuration at its source:

| Image address | RVA | Original | Replacement | Meaning |
| --- | --- | --- | --- | --- |
| `0x150ca064a` | `0x10ca064a` | `0f b6 49 18` | `b1 01 90 90` | CPU layer factories get S=1: `mov cl,1; nop; nop` |

The original bytes are verified in the image and in the live process
(`read 150ca0640`: `40 57 48 83 ec 30 0f b6 51 19 0f b6 49 18 e8 ad`).
D is forwarded unchanged. Keep `0x1431ff98f` too: with S=1 the GPU
atlas layer's device paths return early on `+0x14`, and the other GPU
factories stay null.

With S=1 at `0x150ca064a`:

| Gate | Where | Value |
| --- | --- | --- |
| handler 0 `+0x14` | factory `0x1460e8c80` `+0x10` → layer `+0x14` | becomes 1 |
| node residency global | `[0x1460e8ba1]` | becomes 1 |
| server object gate | `[[0x145f22058]+0xd0]+0x150` | 1 live (`0x9a7a40d0`) |
| `engine+0x3924` | serverstate | 1 live |
| job manager | `[0x14604e1b0]` | null live (so byte 1 stays 0, and updates run through `0x1431e81b0`) |

Resulting chain on level load:
1. The tree setup at `0x1431e3380..` marks node-info byte 0 on flagged
   nodes.
2. `0x1431e5110` sets registry byte 0.
3. The server level-streaming method `0x1425737d0` (vtable slot at
   `0x144df7140`) and level-load finalize `0x14256f8c1` call
   `0x1431e7820 → 0x1431e1c40`, which queues every resident node.
4. `0x1431e8f90` (from `0x142573820` and `0x142577869`) issues
   `0x1431e1600` for each queued node and sets `streamer+0xf5`.

Live readings that must change on a fresh boot and level load:
- `[[0x1460e8c80]+0x10] = 1` and `[0x1460e8ba1] = 1`;
- handler 0 (`streamer+0x1e0`) `+0x14 = 1`;
- registry `[0x1460e8bc8]` byte 0 is 1 after streamer init, and is
  cleared to 0 by `0x1431e7820` once the queue has been built;
- node-info byte 0 is nonzero on the resident nodes;
- `streamer+0xf0` resets below `+0xcc` as loads complete;
- nodes with bit `0x20` rise above 0;
- handler 0's tile table (`+0xb8`) points at pages other than its
  default zero page.

### Systems built by the render module's `+0xa0` hook (`0x1515aef50`)

All of these are gated on the Enable byte unless marked otherwise:
- GenericTransformSpaceProvider
- Mesh
- WasVisible
- LightWrapper (6 lights)
- LensFlare
- Occluder mesh, plane and volume
- the 11 "Misc" systems: RenderVolume, **GroundHeight**, the Radiosity
  and Enlighten systems, the probe systems, VisibleArea
- ReflectionVolumeQuery
- 4 IBL systems
- DistantShadowCacheVolume
- 3 Wind systems
- VisualEnvironment ("Ve")
- MeshDeformer
- TextureSet
- Screenshot
- ResourceRef
- ObjectHighlight
- ObjectOverlay
- RectLightEmissiveMaterial

MeshComputeParameter, WorldRender, WorldRenderSettings and
TransformSpaceProvider are built regardless of Enable. None of them is a
terrain streaming driver. GroundHeight is the render-side ground height
system in the "Misc" category. The streaming driver is the render
terrain instance described above.

### Rejected alternative: injecting a priority list every tick

Injecting a priority list reproduces the render instance's job from
outside. It is recorded below for reference only.

The list format follows from the consumer `0x1431e8270`:

```c
struct TerrainPriorityEntry {   /* 8 bytes */
    uint32_t priority;          /* copied only; 0 is fine */
    uint16_t node;              /* index into streamer+0xa0 nodes */
    uint8_t  flags;             /* bit0 load, bit1 evictable, bit2 aux */
    uint8_t  pad;
};
struct TerrainPriorityList {
    TerrainPriorityEntry *entries;  /* +0x00 */
    uint32_t count;                 /* +0x08 */
    uint32_t pad0;
    uint32_t frame;                 /* +0x10, copied to streamer+0x100 */
    uint32_t pad1;
    int32_t  budgetScale;           /* +0x18, render resets it to 1 */
};
```

How `0x1431e8270` uses it:
- It walks entries from last to first.
- It queues entries with bit 0 set whose node has `+6 & 2 == 0`, up to
  `budgetScale × TerrainStreamingSettings.ActiveFreeStreamingDataLoadJobCount`
  (`[streamer+0x110]+0x24`, live 2) per update.
- It loads queued nodes that lack `0x20`, at most
  `ActiveFreeStreamingDataLoadJobCount` new loads per update, into the
  192 load slots (`DataLoadJobCount`).
- It only evicts entries that carry bit 1.

Call sequence, on the game thread, once per tick after a level reaches
loadstate 7:

1. `reg = [0x1460e8bc8]`. Walk the streamer list at `reg+0xb0` (nodes
   `{next, prev, streamer}`) under `reg+0xd0` with the engine locks
   `0x14091c2c0` and `0x14091e590`, the same way `0x1431e81b0` does.
2. For each streamer with `byte [s+0xf5] != 0`:
   - `n = [s+0x70]`
   - `entries[k] = {0, n-1-k, 1, 0}` for `k < n`, so node 0 (the root) is
     last and loads first, coarse to fine
   - `list = {entries, n, frame++, budgetScale = n}`, so every node queues
     each update and loaded nodes are skipped
   - call `0x1431e6b20(s, &list)`, or store `[s+0x108] = &list` and
     `[s+0x100] = list.frame` directly
3. Keep the entries array and the list header in static storage for the
   process lifetime. The streamer copies entries into its own queue
   (`+0x140`), so the list only has to outlive one update.

This is the same call the render terrain instance makes at `0x143222ce3`
every frame. The difference is the list: all nodes, ordered coarse to
fine, instead of camera-prioritized. Only bit 0 is set, so nothing is
evicted. If the tile pool fills, `0x1431e1600` returns 0 and loading
stops with full coverage at the coarser levels.

Expected change in the live ground truth after deployment:
- nodes with bit `0x20` rise from 0 toward 281;
- `[streamer+0xf0]` drops to small values while loads run;
- handler 0 `[+0xb8]` tiles point at pages other than `0xaa855238`,
  with shift below 5;
- a height read through the handler 0 tile table at a spawn point is
  nonzero;
- players stand on terrain.

### Session notes

No hooks were installed on 9998. It already carried 8 runtime hooks, and
the REPL `unhook` restores all of them together, so hooks were ruled
out. No calls, patches, or other-process access. One Ghidra function
definition was added at `0x1431d3db0` as analysis metadata.
