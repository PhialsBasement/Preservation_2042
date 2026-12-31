# Dedicated Mode in the Retail BF2042 Client: Historical Notes

> **Superseded where conflicting by the [2026-09-18 dedicated-path audit](DEDICATED_PATH_AUDIT.md).**
> The native server-init slot is a false-return stub; a working dedicated boot is not
> established. Earlier assumptions about flags dying at construction, editor modules,
> window suppression, the app/game +0x68 slots, and default network binding were wrong.
> The patch ideas below are historical, unvalidated proposals, not an implementation plan.

Every address is an image address (base `0x140000000`; RVA = address minus `0x140000000`; use PE section mapping for file offsets). Claims marked UNPROVEN have no decompile, disassembly, xref or live read behind them yet.

---

## 1. What dedicated mode IS in this build

There are **three separate things** in this binary that all carry the word "dedicated", and conflating them has burned this project before. They are independent:

| Thing | Where it lives | What it controls |
| --- | --- | --- |
| **App isServer flag**, `app+0x38` | written once by the App constructor `FUN_1507cba10` at `0x1507cba61` | server startup selector: rendering gates, server filesystem, tick dispatch, module list; window remains and server init is stubbed |
| **App isDedicated flag**, `app+0x39` | written only by `FUN_143016310` at `0x143016332` from the `-dedicated` switch | two readers, one module removed, carried as a byte pair |
| **Dedicated mode object**, class `DedicatedServer` | built by `FUN_142567d40`, selected by the mode factory | the frame pacer that replaces the render loop |

The mode object is the thing the brief calls "dedicated mode". It is a **0xf0-byte object with a 2-slot vtable at `0x144df7410`** whose only real method is `Update`, and whose `Update` (`FUN_1425766d0`) is a fixed-timestep clock-sleep pacer with a spike histogram. It touches no swapchain, no device, no present. That is literally what dedicated mode does instead of rendering: it sleeps to a target rate and publishes a tick-health message every ten seconds.

**What retail pins off:**

- `app+0x38` (isServer) is hardcoded to 0 at the single construction site: `0x1507e2099` holds `31 D2` (`xor edx, edx`). Nothing in the image ever writes `app+0x38` to 1.
- The platform enum is pinned to 0 (win32) by `xor ecx, ecx` at `0x143016330`, immediately before the tail jump into the platform setter. The setter runs exactly once per process.
- The mode name global at `0x14575a260` always holds the empty string, so every name comparison in both factory copies fails and `"Dedicated"` can never be matched by name.
- The two mode-factory override bytes `gameObject+0x238` and `gameObject+0x239` both start zeroed (`mov word ptr [rbx+0x238], di` with `edi = 0` at the end of `FUN_14035d7e0`).

**2026-09-18 correction:** substantial server machinery survives, but native game server-init slot +0x40 is `0x14035ef90`, a false-return stub. The outer initializer ignores its return; subsequent server ticks require a manager that this slot does not create. Three flag changes do not establish a working server. See the new audit for the surviving client-driven creator route.

---

## 2. The mode factory and the full mode table

### Two copies, two game classes

There are exactly two mode factories, and they belong to two parallel game classes.

| | Base game class | Derived game class |
| --- | --- | --- |
| size | 0x210 | 0x240 |
| constructor | `FUN_14035d8e0` | `FUN_14035d7e0` |
| primary vtable | `0x14470da18` | `0x14470e220` |
| factory, slot 15 (`+0x78`) | `0x14035d5d0` (inlined copy B) | `0x14035d540` wrapper, tail-calls `0x1423a5440` (copy A) |
| override preamble | absent | present |
| render-module slot 12 (`+0x60`) | `0x14035f010`, allocates 0xa0 | `0x14035efa0`, allocates 0xb0 |
| sim-object slot 16 (`+0x80`) | `0x14035d3f0`, allocates 0x560 | `0x14035d330`, allocates 0xc8 + 0x5c0 |
| slot 18 (`+0x90`) | `0x14035da10`, builds ServerManager via `FUN_142567e40` | `0x14035d930`, builds derived ServerManager and arms the override |

Slots that differ between the two vtables (verified side by side for slots 0 to 25): 0, 9, 12, 15, 16, 17, 18, 20, 21. Slot 7 (`0x140360c90`) and slot 23 (`0x14035e210`) are shared.

The app factory `FUN_14035a210` installs app vtable `0x14470d800`, whose slot `+0x138` is `0x14035d7e0` directly, so **the process you care about builds the derived 0x240 game class and uses copy A**, the one that honours the override. Read `*(void**)gameObject` and compare to `0x14470e220` to confirm at runtime.

Neither factory is reachable by a direct call. `0x14035d5d0` and `0x14035d540` have zero callers; each appears in exactly one aligned qword slot image-wide (`0x14470da90` and `0x14470e298`, which are the two vtables at `+0x78`). `0x1423a5440` has exactly one rel32 caller, `0x14035d5bf`, and zero data references.

### The descriptor copy A reads

`FUN_14035d540(hostCtx, request)` packs a 0x28-byte block at `rsp+0x50` and calls `FUN_1423a5440(hostCtx + 0x220, block)`:

| offset | source | use |
| --- | --- | --- |
| +0x00 | `*(u64*)(hostCtx+0x28)` | allocator, passed to `FUN_1409233c0(size, alloc)` |
| +0x08 | `hostCtx + 0x48` | the `Clock*`, ends up at mode+0x28 |
| +0x10 | `*(u32*)(hostCtx+0x138)` | target Hz (ForceSimRate) |
| +0x18 | `*(char**)request` | mode name pointer |
| +0x20..+0x24 | `*(u32*)(request+8)` and `*(u8*)(request+0xc)` | five flag bytes f8, f9, fA, fB, fC |

Note the correction: `+0x00` is the allocator and `+0x08` is the Clock, the reverse of an earlier writeup. The call at `0x14035d5bf` is `E8` followed by `add rsp,0x88 / ret` at `0x14035d5cb`, so the object returns straight through.

Ghidra's function entry for the wrapper is misaligned. Ghidra says `SelectGameMode` at `0x14035d560`; the real body starts at `0x14035d540`. The bytes at `0x14035d55f` are `48 81 C1 20 02 00 00` (`add rcx, 0x220`), and Ghidra's entry lands one byte inside it, decoding a 32-bit `add ecx, 0x220`. **Anyone re-deriving this must `create_function` at `0x14035d540` first.**

### The full mode table

Name strings are contiguous at `0x14470e548`: `Unknown`, `GameSimulationLoop` (0x550), `RenderFrames` (0x568), `Dedicated` (0x578), `Networked` (0x588), `Sleeping` (0x598), `FastForward` (0x5a8), `waitServerJob` (0x5b8), `GameSimulation` (0x5c8).

| Mode | Name string | Size | Constructor | Vtable | Self-name | Dtor / Update |
| --- | --- | --- | --- | --- | --- | --- |
| RenderFrames | 0x14470e568 | 0x50 | `0x14258df20` | `0x144df8f68` | 0x14470e568 | `0x14258f450` / `0x14259b900` |
| **Dedicated** | 0x14470e578 | **0xf0** | **`0x142567d40`** | **`0x144df7410`** | `0x144879760` "DedicatedServer" | `0x142569140` / **`0x1425766d0`** |
| Networked | 0x14470e588 | 0x50 | `0x14258de90` (thunk to `0x14e9684c0`) | `0x144df8f48` | `0x144df8f58` "NetworkedClient" | `0x14258f450` / `0x14259b630` |
| Sleeping / Default | 0x14470e598 | 0x58 | copy A inlines; copy B calls `0x14258bba0` (thunk to `0x14e964c70`) | `0x144a4ed68` (copy A) / `0x144df8f28` (copy B) | `0x144729708` "Default" | `0x1423a46e0` / `0x1423ac4c0` (copy A) |
| FastForward | 0x14470e5a8 | 0x38 | `0x14258bc10` | `0x144df8f38` | 0x14470e5a8 | `0x14258f330` / `0x14259b560` |

String comparison is `FUN_14091c370(a,b)`, which returns true on match. All five constructors call base ctor `0x143003220`, a bare `jmp 0x15078b110`.

A sixth 2-slot mode vtable exists at `0x144df8f28` = {`0x1423a46e0`, `0x14259b1f0`}, referenced only from `0x14e964c96`, and is unreachable from copy A.

### Base constructor `FUN_15078b110(mode, ctorArgs, name)`

Writes `mode+0x00 = 0x144ecf278` (abstract base vtable), `+0x08 = 0` (refcount), `+0x10 = name`, `+0x18 = dword ctorArgs+0x08` (Hz), `+0x20 = 1000000000 / Hz` (tick period ns), `+0x28 = ctorArgs+0x00` (the Clock), `+0x30 = flag word`.

`+0x30` is masked before any constructor ORs into it: first `and [r14+0x30], edx` where `edx = *(u32*)0x14f21556d ^ 0xdb4372b2 = 0x24bc8d4c ^ 0xdb4372b2 = 0xfffffffe`, then `and ecx, 0xfffffff1`, then bits 1 to 3 are refilled from ctorArgs bytes `+0x0c/+0x0d/+0x0e`, which both factory copies hardcode to zero. So after construction bits 0 to 3 of `+0x30` are `0b0001` for Dedicated and NetworkedClient, `0b0000` for the rest. Bits 4 to 31 are whatever the allocator returned. The claim `+0x30 == 1` exactly is overclaimed.

### Exact mode-selection logic, in evaluation order

Request shape: `{const char* name @+0x00; u8 f8 @+0x08; u8 f9 @+0x09; u8 fA @+0x0a; u8 fB @+0x0b; u8 fC @+0x0c}`.

1. `name == "RenderFrames"` -> RenderFrames. There is **no empty-name default** for it.
2. `(f8 != 0 AND name empty) OR name == "Dedicated"` -> **Dedicated**. Copy A widens the first clause to `((f8 != 0 OR bVar2) AND name empty)`, where `bVar2 = subObj[0x18] != 0 AND subObj[0x19] != 0`, i.e. `gameObject+0x238` and `+0x239` both nonzero.
3. `(fA == 0 AND f9 != 0 AND name empty) OR name == "Networked"` -> Networked.
4. `(fB == 0 AND name empty) OR fC != 0 OR name == "Sleeping"` -> the 0x58 class with `mode+0x54 = 0`.
5. `name == "FastForward"` -> FastForward.
6. otherwise -> the 0x58 class with `mode+0x54 = 1`.

Branch addresses in copy A: `0x1423a54cc` (`cmp byte [rbx+0x20],0 / jnz / test sil,sil / jz`, then `cmp byte [rdi],0 / jz 0x1423a56b2`), `0x1423a54f7`, `0x1423a554b`, `0x1423a5575`, with the override preamble at `0x1423a544f`. `0x1423a56b2` is `mov ecx,0xf0 / call 0x1409233c0 / call 0x142567d40`. Copy B: `0x14035d659`, `0x14035d6ab`, `0x14035d703`.

Correction to an earlier writeup: `mode+0x54` is **0** for the name "Sleeping" and **1** for the unmatched fallthrough, the reverse of what was reported. The discriminator is used in `FUN_1423ac4c0`'s sync-mode-2 path as the second argument to `Clock::Sleep`; every other mode passes 0 there. It is a precise/busy-wait flag, so the default mode sleeps precisely and "Sleeping" does not.

### Who calls the factory, and what values it really gets

Game vtable slot 7 (`+0x38`) is `FUN_140360c90`, shared by both game classes (`0x14470da50` and `0x14470e258` both hold it). It produces every request field:

- `name = *(char**)0x14575a260` (read at `0x140360c9a`)
- `f8 = (gameObject+0xf0 == 0)`
- `f9 = (gameObject+0xf0 != 0 AND gameObject+0x108 == 0)`
- `fA = byte at gameObject+0x145`
- `fB = GameRenderSettings.Enable`, fetched by caching `FUN_1413915f0(*(void**)0x145d65140, 0x145fed6c0)` into the global `0x14575a2d0` and reading `+0x16c` (read at `0x140360d0f`)
- `fC = 0` hardcoded

It then calls slot 15 (`[vtable+0x78]`), stores the result at `gameObject+0x78` with refcount inc/dec, propagates `(mode[0x30] & 1)` into `*(0x145f31400)+0x54` and `*(0x145f22058)+0x54` when those globals are nonzero (`0x140360d6b`), and calls `FUN_1425755d0(gameObject+0x108)` when `+0x108` is nonzero.

**The mode name is always empty.** `0x14575a260` is a std::string whose buffer pointer is `0x1457a1880`, the engine's shared empty-string buffer (that pointer appears in 817 data slots image-wide). Exactly three sites reference the global: the read at `0x140360c9a`, the static constructor at `0x146c48261`, and the atexit destructor at `0x143d209d7`. The constructor explicitly builds it empty: at `0x146c48250`, `xor r8d,r8d` (length 0), `rdx = 0x14470d5c9` (an empty literal), `rcx = 0x14575a260`, `call 0x14091c080`, whose length==0 branch stores the shared empty buffer. Nothing ever assigns a non-empty value.

**Consequence for the values this build actually produces at init:** `FUN_140359410` zeroes `+0xf0` and `+0x108` and does `mov word ptr [rsi+0x144], 0x100`, so `+0x144 = 0` and `+0x145 = 1`. `FUN_14035e720` fills `+0xf0` from slot 16 **before** calling slot 7, so at init `f8 = 0` and `fA = 1`. With the name empty, rules 1, 2 and 3 all fail and the mode is **always the 0x58 Default class**, with `mode+0x54 = 1` when Enable is set and `0` when it is clear. GameRenderSettings.Enable cannot select Dedicated. That corrects an earlier claim that Enable == 0 selects Sleeping "instead of the normal fallback": both outcomes are the same class.

The surviving `f8`-based route to Dedicated is a slot 7 call made while `gameObject+0xf0` is NULL, which means before init or after the teardown store at `0x140361640`. That route works in both game classes.

### The override, and its complete producer chain

`gameObject+0x220` is a 0x20-byte delegate sub-object built at the end of `FUN_14035d7e0`: `+0x220 = vtable 0x14470dc88`, `+0x228 = FUN_14035a7f0(obj)` which is literally `mov rax,rcx; ret` so it is the gameObject itself, `+0x230 = 0x14035a3d8` which is `mov rax,[rcx]; jmp [rax+0x38]`, a tail call into game slot 7. Vtable `0x14470dc88` has exactly 3 slots (`0x1423a90f0`, `0x141392ca0`, `0x14035a4a0`); the qword after them is the ASCII "OutOfMemory". So the sub-object is a re-evaluate-the-mode delegate carrying two configuration bools at `+0x18`/`+0x19` = `gameObject+0x238`/`+0x239`.

Both bytes have producers. An earlier finding that they have none is **overturned**:

- `+0x239`: derived game slot 18 (`+0x90`) is `FUN_14035d930`. At `0x14035d99e` it does `lea rcx,[rdi+0x220]`, `mov r8,[rip+0x5bc46ac]` (= the global `0x145f22058`), `add r8,0x18`, and calls `FUN_1423a9140`. That function is `cmp byte [rdx+0x2e],0 / sete al / mov byte [rcx+0x19],al / jmp 0x141392eb0(bus, 0xea20d836, subObj, 0xff)`. So `+0x239 = (param_2[0x2e] == 0)` and the sub-object is registered as a listener on the bus at `*(0x145f22058)+0x18`.
- `+0x238`: slot 0 of the sub-object's vtable, `FUN_1423a90f0`, the message handler. It checks `dword [rdx+0xc] == 0xf5e71a27`, loads `rax = [rdx+0x30]`, checks `byte [rax+0xa2c0] == 0`, bails if `[rcx+0x18]` is already set, then `mov byte [rcx+0x18],1` at `0x1423a9113`, and if `+0x19` was nonzero does `mov rcx,[rcx+8]; jmp [r8+0x10]`, calling `0x14035a3d8(gameObject)` = game slot 7.

So the engine's own force-dedicated route is: arm `+0x239`, publish message id `0xf5e71a27` on the bus, the handler sets `+0x238` and re-selects the mode, `bVar2` is true, the name is empty, and the factory builds the 0xf0 DedicatedServer object. The message class is constructed at `0x15244d840` (vtable `0x144dfad00`, descriptor `0x145f42808` carrying hash `0xea20d836`, id `0xf5e71a27`, prio `0xff`, payload at msg+0x30) and published at `0x14eaf3a70`-`0x14eaf3a90`.

The earlier scans missed the writes because the store scan looked only for disp32 forms at `0x238`/`0x239` and could not see a disp8 `[rcx+0x18]` write through a sub-object pointer. An encoding-level sweep for `lea`/`add` of `0x220` finds 1424 well-formed sites image-wide, of which three are in the game module: `0x14035d55f` (the factory wrapper), `0x14035d99e` (the producer), and `0x14036fd12` (ruled out, the same function reads `[rbx+0x268]`, beyond the 0x240 object).

Base-class slot 18 is different: `FUN_14035da10` allocates 0x160 and calls `FUN_142567e40`, the ServerManager constructor.

---

## 3. The DedicatedServer object

### Layout, 0xf0 bytes, store by store

| Offset | Type | Meaning | Where set |
| --- | --- | --- | --- |
| +0x00 | vtable | `0x144df7410` | `lea rax,[0x144df7410]` at `0x142567d59` |
| +0x08 | u32 | refcount, 0 | base ctor |
| +0x10 | char* | `0x144879760` "DedicatedServer" | base ctor, passed in R8 |
| +0x18 | u32 | target Hz | base ctor, from descriptor Hz |
| +0x20 | s64 | tickPeriodNs = 1e9 / Hz | base ctor |
| +0x28 | Clock* | from `hostCtx+0x48` | base ctor |
| +0x30 | u32 | flags, `or dword [rbx+0x30],1` at `0x142567db6` | ctor |
| +0x38 | s32 | last-seen sync mode | Update |
| +0x3c | s32 | tick counter | `FUN_142578310` |
| +0x40 | s32 | hitch count | `FUN_142578310` |
| +0x44 | s32 | `timeGetDevCaps().wPeriodMin` in ms | `0x142567de5` |
| +0x48 | s64 | reported delta ns | Update |
| +0x50 | double | sim time | Update |
| +0x58 | double | last real time | Update |
| +0x60 | double | measured catch-up loop duration accumulator | Update |
| +0x68 | double | resync accumulator, more than 2s behind | Update |
| +0x70 | double | window peak frame time | `FUN_142578310` |
| +0x78 | double | next report time, init 10.0 (`mov rax,0x4024000000000000`) | ctor |
| +0x80 | s64 | measured raw delta | Update |
| +0x88..0xaf | HighResTimer | `call 0x14139a430` (jmp to `0x14b7a69f0`), sets `[4] = 1.0 / QPF` | ctor |
| +0xb0 | double | window max delta | |
| +0xb8 | double | last timer read | |
| +0xc0 | double | window accumulated delta | |
| +0xc8..0xe7 | s32[8] | frame-ratio histogram, zeroed by two `movups` | ctor |
| +0xe8 | bool | windowJustReset (`mov byte [rbx+0xe8],dil`, dil=0) | ctor |

Size 0xf0 confirmed twice: `mov ecx,0xf0` at `0x1423a56b5` in the factory, and `FUN_141e77530(param_1,0xf0)` in the dtor `0x142569140`.

The `+0x60`/`+0x68` names are corrected from an earlier writeup. `+0x60` accumulates `(timeAfterSleep - this->0x58)`, the duration actually spent in the catch-up loop, rather than an overshoot. `+0x68` accumulates `(nowSec - newSimTime)` and is touched only when the lead falls below `_DAT_144a71770`, which reads back from the image as the double `-2.0`, at which point simTime is snapped forward.

### `+0x44` is not a tick rate

Disassembly at `0x142567dba`: `lea edx,[rdi+0x8]` (edx = 8), `lea rcx,[rsp+0x30]`, `mov dword [rbx+0x44],0x270f` (9999), `call qword [0x144666000]`, `test eax,eax`, `jnz`, `mov eax,[rsp+0x30]`, `mov dword [rbx+0x44],eax`. That is `timeGetDevCaps(LPTIMECAPS, 8)` returning 0 on success, with `wPeriodMin` as the first dword of TIMECAPS. 9999 is the failure fallback, not a port.

Corroboration: `0x144666000` has exactly two readers, `0x142567de5` and `0x143018a7a`, and `FUN_143018870` uses it as the textbook `timeGetDevCaps` / `timeBeginPeriod` pair with `DAT_144666098`. Live IAT values `0x6ffffd0635d0` and `0x6ffffd0635c0` are 0x10 apart in one module (winmm).

In Update the field is consumed as `dVar11 = (double)*(int*)(this+0x44) * 0.001` (constant at `0x144792c28`), giving seconds, and the catch-up sleep engages only when the lead exceeds it. The 9999 coincidence with the REPL ports is exactly that, a coincidence.

### The vtable: 2 slots

`0x144df7410` = `{0x142569140, 0x1425766d0}` = `{dtor, Update}`. The 16 bytes immediately before it are the ASCII `"HasLoadSession\0\0"` (`0x144df7400` = `0x5364616f4c736148`, `0x144df7408` = `0x6e6f69737365`), so the table genuinely starts at `0x144df7410`.

The next block, `0x144df7420`..`0x144df7500` (29 slots) and `0x144df7508`..`0x144df7678` (47 slots), belongs to a **different, multiply-inherited 0x200-byte class**: `FUN_142569580` decompiles to `*param_1 = &DAT_144df7420; param_1[0x1c] = &DAT_144df7508; ... FUN_141e77530(param_1,0x200);` where `param_1[0x1c]` is object+0xe0. The .rdata block terminates at `0x144df7680`, which holds `"DestructionManager\0"`.

Xrefs agree: `0x144df7410` has refs from `0x14256914a`/`0x142569153` (dtor) and `0x142567d59`/`0x142567d69` (ctor); `0x144df7420` from `0x14256958f`/`0x142568fca`/`0x14e8f83b5`; `0x144df7508` from `0x14256959e`/`0x142568fd7`/`0x14e8f83bf`. Sampled interior slots `0x144df7418`, `0x144df7428`, `0x144df7510` return zero xrefs.

**Earlier claims of 36 or 78 slots are superseded.** Those readings walked forward past the table end into the adjacent class's vtable. The slot values quoted in those writeups (`[+2]=0x142569580`, `[+13]=0x14256f100`, etc.) are real qwords, but they belong to `0x144df7420`, not to the DedicatedServer table. Residual uncertainty: the 2-slot reading rests on the string boundary plus `FUN_142569580` installing `0x144df7420` as another class's primary vtable, which is strong but still awaits cross-checking by a third method.

This is bounded by the base class: `PTR_FUN_144ecf278` = `{0x143003630, 0x143879584}`. `FUN_143003630` is `*param_1 = &PTR_FUN_144ecf278; if ((param_2 & 1) != 0) FUN_141e77530(param_1,0x38);`, so the base object is 0x38 bytes. `0x143879584` is a bare 6-byte thunk `ff 25 ae c9 de 00` = `jmp qword [0x144665f38]`, and that address appears in 5444 distinct 8-aligned qword slots image-wide, the signature of a shared abstract-method stub. Treat "`__purecall`" as a functional description; the import name behind `0x144665f38` is UNPROVEN (live IAT `0x6fffe9696e90`, a module distinct from kernel32 and winmm). `0x144ecf278` has exactly 6 xrefs, all inside `FUN_15078b110`, `FUN_143003630` and `FUN_143003410`.

**Every concrete mode class therefore has exactly 2 virtuals, and `Update` is the only method each mode overrides.** There is no hidden per-mode virtual surface.

### What `Update` does: `FUN_1425766d0(this, TickResult* out, FrameInput* in)`

1. **Unconditional pre-sleep.** Before any pacing logic: `if (0 < *(longlong*)(param_3 + 4)) clock->Sleep(*(longlong*)(param_3 + 4), 0);` where `param_3` is `int*`, so that is `in+0x10`. The caller can make the dedicated mode sleep an arbitrary amount every tick regardless of sync mode.
2. Reads `in[0]` as sync mode 0/1/2, caches it at `this+0x38`, and reinitialises the whole stats window when it changes.
3. **Sync mode 1 or 2:** `dVar5 = simTime - nowSec`; if the lead exceeds `minPeriodSec` (= `this->0x44 * 0.001`) it runs `do { Sleep(remaining * 1e9); GetTime(&t,1); remaining = lead - elapsed; } while (minPeriodSec * 0.5 < remaining);` with 0.5 at `0x144746cc8`.
4. **Sync mode 0** free-runs, gated on `(*(uint*)(param_1+0x30) >> 1 & 1)`, which is bit 1 of the flag word and is 0 after construction.
5. Every tick: `ratio = frameSeconds / (tickPeriodNs * 1e-9)` bumps one of eight s32 buckets at `+0xc8`..`+0xe4`. The seven thresholds, read out of the image as IEEE doubles, are exactly 0.5 (`0x144746cc8`), 0.75 (`0x144952a80`), 0.95 (`0x144952a98`), 1.05 (`0x144df78d0`), 1.25 (`0x144df78d8`), 1.5 (`0x14494f7b8`), 2.0 (`0x14472bfb0`).
6. Always writes `out+0x20 = 1` substep.

The only calls in the body are Clock vtable slot 0 (GetTime) and slot 1 at `+8` (Sleep), `FUN_14139e2b0`/`FUN_14139d2e0` (the hi-res timer at `this+0x88`), `FUN_143dd0f70` (a 4-instruction `mov qword [rcx],0; mov rax,rcx; ret`) and `FUN_142578310`. There is no swapchain, device or present. Constants `0x14470e688` = 1e-09 and `0x14470e6a0` = 1e9 confirmed as doubles.

### The tick-health message, the only output

`FUN_142578310(this, lastFrameSeconds)` is the tail of Update. It bumps `+0x3c`, tracks the window peak at `+0x70`, and increments the hitch counter at `+0x40` by `(uint)(tickPeriodNs * 1e-9 * 2.0 <= lastFrameSeconds)` with 2.0 at `0x14472bfb0`.

Report trigger: `this->0x58 + (float)(this->0x48 * 1e-9) * 0.5f > this->0x78`, with 0.5f at `0x144710d24`. On trigger it builds the message with `FUN_1442bde70`, which calls `FUN_14138d330(msg, 0x7c813e9e, 0x731ab6fc, 0xff)` storing `msg+0x08 = 0x7c813e9e`, `msg+0x0c = 0x731ab6fc`, `msg+0x10 = 0xff`, and installs `PTR_LAB_144e07b08`. It copies in tick count, `+0x58`, `+0x60`, `+0x68`, `+0x70`, `+0xb0`, hitch count, `+0xe8`, mean = `+0xc0 / tickCount`, and all eight buckets, then dispatches with `FUN_141390940(PTR_PTR_145d65148, msg)`, which tail-calls `FUN_141392570`.

`FUN_141392570` binary-searches a subscriber map keyed on `(int)param_2[1]` (msg+0x08, i.e. `0x7c813e9e`), gates each handler on `(int)param_2[2] == 0xff || handler[2] == 0xff || equal`, and calls each handler's vtable slot 0 as `(**(code**)*puVar10)(puVar10, msg)`. Afterwards it zeroes the window and sets `+0x78 = this->0x58 + 10.0` (`0x14472bfb8`).

### Diff against the non-dedicated modes

| | Dedicated `0x1425766d0` | RenderFrames `0x14259b900` | FastForward `0x14259b560` | Default/Sleeping `0x1423ac4c0` | NetworkedClient `0x14259b630` |
| --- | --- | --- | --- | --- | --- |
| object size | 0xf0 | 0x50 | 0x38 | 0x58 | 0x50 |
| calls Clock slot +8 (Sleep) | yes | **no** | **no** | yes | yes |
| catch-up sleep loop | **yes, only one** | no | no | no | no |
| 8-bucket histogram | **yes, only one** | no | no | no | no |
| drift accounting | yes | no | no | no | no |
| substeps > 1 | no, hardcoded 1 | no | no | no | **yes**, clamped to `in+0x08` |
| `mode+0x30` bit 0 | **set** | clear | clear | clear | **set** |

RenderFrames only reports elapsed wall time. FastForward always reports `this+0x20` (the fixed tick period) as the delta while still reporting real elapsed in `out+0x10`/`out+0x18`.

**Load-bearing conclusion:** in RenderFrames mode the present is the frame limiter and the mode object is a passive stopwatch. A process that never presents has no frame limiter unless it is in Dedicated, Default/Sleeping or Networked mode. Removing GPU work without also moving off RenderFrames gives you a spinning process.

The RenderFrames object is trivial and is **not** what creates the renderer. Its whole body: `thunk_FUN_15078b110(this, arg, 0x14470e568); *this = &PTR_LAB_144df8f68; (*(code*)**(undefined8**)this[5])(this[5], this+7, 1); this[8] = this[7]; *(u32*)(this+9) = 2;` That is one job/timeline registration and a kind field.

---

## 4. The platform enum

### There is no platform enum global

`FUN_14b73d6b0(enum)` is 76 instructions and writes **two string pointers and nothing else**. `movsxd rbx,ecx`; `call 0x144406190` (enum to PascalCase name); `mov qword [0x145591010],rax` at `0x14b73d6c0`. Then `cmp ebx,0xb / ja default` and a 12-entry jump table (walked by hand at file offset `0x1388ea4`, entries 0 to 11 landing on `0x14b73d6e3`..`0x14b73d7bf`), each case doing `lea rax,[lowercase string]` + `mov qword [0x145591018],rax`. The default at `0x14b73d7d3` stores an immediate 0 to `0x145591018`, so there are **13** stores to that global.

**No integer is written to memory anywhere in the function.** There is nothing to poke. Changing the platform means calling the setter.

### The complete enum, all three directions

| Value | lowercase (`0x145591018`) | PascalCase (`0x145591010`) | Parser also accepts |
| --- | --- | --- | --- |
| 0 | `0x1448acbb8` win32 | `0x1448b04ac` Win32 | Windows |
| **1** | `0x1448acbc0` dedicatedserver | `0x144879760` **DedicatedServer** | **`0x1447ba9e0` "any"** |
| 2 | `0x1448acbd0` gen4a | `0x1448b097c` Gen4a | Xb1 (`0x1448ad284`) |
| 3 | `0x1448acbd8` gen4b | `0x1448b0984` Gen4b | Ps4 (`0x1448ad298`) |
| 4 | `0x144847a28` android | `0x1448ad450` Android | |
| 5 | `0x144847a30` ios | `0x1449e91c8` iOS | |
| 6 | `0x1448acbe0` linux | `0x1448ad498` Linux | |
| 7 | `0x1448acbe8` osx | `0x1449e9130` OSX | |
| 8 | `0x144847aa0` nx | `0x1449e91e8` NX | |
| 9 | `0x1447a0828` ps5 | `0x1448ad4c8` Ps5 | parser's fallback return |
| 10 | `0x144847aac` stadia | `0x1448ad4e0` Stadia | |
| 11 | `0x1447a082c` xbsx | `0x1448ad4f8` Xbsx | |
| 12 | (out of range, NULL) | `0x144e76b20` PlatformCount | |
| other | NULL | `0x144712460` InvalidEnumValue | |

`FUN_144406190` (enum to PascalCase) has exactly three callers image-wide: `0x1413b9fe1`, `0x1415d4a8d` and `0x14b73d6bb`. `FUN_142be7cc0` (name to enum) has exactly **one** caller, `0x142568035`.

### The pin

`FUN_143016310` is 14 instructions: `push rbx / sub rsp,0x20 / mov rbx,rcx / xor r8d,r8d / lea rcx,[0x144ed0118] / xor edx,edx / call 0x1413aa1d0 / test rax,rax / setne al / xor ecx,ecx / mov byte [rbx+0x39],al / add rsp,0x20 / pop rbx / jmp 0x141388d70`. `0x141388d70` is a single `jmp 0x14b73d6b0`.

A rel32 scan at all four alignments for anything solving to `0x141388d70` returns exactly one hit, `0x14301633b`, the `E9` above. No absolute 8-byte reference exists. The same scan on `0x14b73d6b0` gives only the thunk's jump. **The platform setter runs exactly once per process, with ECX = 0.**

### Does the platform matter?

Two consumers, one cosmetic and one real.

**`0x145591010` (PascalCase) has ten call sites through the getter `FUN_141388d50`** (a one-line `return PTR_s_Win32_145591010;`):

- `0x14256802d` in `FUN_142567e40`, the **only runtime branch on platform in the image**
- `0x143016476` in ConfigApplySibling (`0x143016340`), which splices the name into the `-branch` value
- **seven path builders**: `0x142e7aeb2`, `0x142e7b09d` (`FUN_142e7a6e0`); `0x142e874a6` (`FUN_142e87400`, builds `/native_data/Data/` + Platform + `/loc/`); `0x142e88c88` (`FUN_142e88c30`, builds Platform + `/` for the superbundle mount that also tests `/native_data/Data/kelvin.toc`); `0x142ea7779`; `0x142ecc74b`, `0x142ecc7eb`, `0x142ecc87b` (`FUN_142ecc570`, builds `/LCU/<name>_<Platform>` and, with a zero 4th argument, `/native_data/Patch/<name>_<Platform>` and `/fs/<name>_<Platform>`)

So the brief's "the platform name is cosmetic" is **overturned for `0x145591010`**, but the practical consequence cuts the other way: set the platform to 1 and seven consumers start looking for `DedicatedServer`-flavoured asset paths that a retail install does not ship.

**The one branch, and it is inert.** In `FUN_142567e40` at `0x14256802d`: `call 0x141388d50 / mov rcx,rax / call 0x142be7cc0 / cmp eax,1 / jz 0x142568067`, skipping `mov dword [rbp+0x67],0xfee71840 / lea rcx,[0x144df7711] / call 0x1407fea10 / call 0x142e7e200`. The whole thing is nested inside the dedicated guard at `0x142567fec` (`cmp byte [rdi+0xcc],r13b` with `r13 = 0`).

Two corrections. The seed `0x2b5cc` with `0x144df7711` ("mpulseResponse") is deliberate compiler constant-folding, not a Ghidra off-by-one: `FUN_1407fea10` is `h = h*0x21 ^ tolower(c)` and `0x1505 * 0x21 ^ 'i' = 0x2b5cc` exactly. The resulting hash is `0xc78b9d9d`, computed both ways, rather than the `0xec3f4df4` reported earlier.

And it is **not a failure path**. `FUN_142e7e200` takes a lock on `DAT_1460999e0`, pushes two u32s into the set at `DAT_14609a988` via `FUN_142e87a10`, and unlocks. Control falls straight through to `0x142568067`. All it does on a dedicated platform is **skip registering two resource type ids** (`0xfee71840` and ImpulseResponse `0xc78b9d9d`, convolution reverb). And the set it writes is write-only: a rel32 scan over `0x14609a900`..`0x14609aa80` finds only the two `lea` instructions inside `FUN_142e7e200` itself, and no absolute reference exists. So even if the branch fired, the behaviour delta is zero. **Spend your effort elsewhere.**

**`0x145591018` (lowercase) has three consumers** through `FUN_141388d60`: `0x1422aa340`, `0x14d812972`, `0x14ec44c51`. The shape in `FUN_1422aa280`: call `FUN_142e800f0(guid, plainName, 0, 1)`; on NULL, build `<lowercase platform>` + `/` (`0x144795a94`) + plainName and call again; on a second failure with a flag set, fall back to `FUN_142e80140(guid, &PTR_DAT_145e904a0)`. It is an **asset-lookup variant prefix**, so calling it purely cosmetic is wrong, but nothing branches on it.

### A second, real platform enum that does drive behaviour

`FUN_1413b69d0(char flag, ..., char* a, char* b)` allocates 0xb8 and sets the u32 at `+0x50` to `(flag != 0)`. It ends with `FUN_1413bb8d0(&DAT_145db05c8, obj)` then `FUN_1413b6b30(DAT_145db05c8, param_2)`. `FUN_1413b6b30` calls `FUN_1413b8310(obj)` at `0x1413b6d4c` (its only referrer), which passes `*(u32*)(obj+0x50)` as the 4th argument of `FUN_1413b9f20`. That calls `FUN_144406190` on it and matches the PascalCase name against the `platforms` array (`0x1447a1570`) of each entry in the `profiles` document (`0x1448b0970`), with Xb1 aliased to Gen4a and Ps4 to Gen4b, then range-checks against `minThreadCount` (`0x1448b0990`) and `maxThreadCount` (`0x1448b09a0`).

**This selects a thread-pool profile.** Platform 0 picks the Win32 profile; platform 1 would pick a DedicatedServer profile. It affects worker counts and priorities, and touches no rendering.

The feed is conditional, which matters. `FUN_1430176c0` is the only caller of `FUN_1413b69d0` (tail `jmp` at `0x14301774c`). It is guarded twice: at `0x14301770e` it calls `FUN_1420a2390(settings[+0x20], 0x14470d5c9)` and does `test eax,eax / jz 0x143017751` (a non-empty test against the empty string at `0x14470d5c9`), and at `0x14301771d` it calls context vtable slot `+0x188` and does `test al,al / jnz 0x143017751`. Only when both pass does it reach `movzx ecx,byte [rbx+0x38]` at `0x143017735`.

A related parser `FUN_1415d4050` does the same profiles/platforms match for `namedPriorityLists` (`0x1448e49a8`) and `priorityList` (`0x1448b09c8`); its platform enum is its own 4th argument, and it lacks the Xb1/Ps4 aliasing.

### A third enum that is a trap

The DirtySDK config override parsers read `*(int*)(*(longlong*)(ctx + 8) + 0x534)` and compare against 0 to 4: GameplayUser (`0x144879740`) = 0, HttpUser (`0x144879750`) = 1, **DedicatedServer (`0x144879760`) = 2**, Tools (`0x144879770`) = 3, LimitedGameplayUser (`0x144879778`) = 4. `FUN_1411f9b20` parses keys prefixed `Override_ConnApi_` (`0x1448796b0`), splits on `_` (`0x144788138`), and applies the address/port override only when the role token matches.

A byte scan for `83 b8 34 05 00 00` finds exactly 28 sites, all inside `0x1411f9c81`..`0x1411fb0ba`, with immediates {1,2,3,4}. **Keep this 2 distinct from the platform 1.** It shares the string, but belongs to a different namespace.

### Why "DedicatedServer" looks more important than it is

`0x144879760` has exactly 11 code references in 6 roles: seven Blaze ClientType enum tables (`0x1411f9c99`, `0x1411fa029`, `0x1411fa379`, `0x1411fa6c9`, `0x1411fa9fc`, `0x1411fad19`, `0x1411fb049`), the mode-object constructor `0x142567d4a`, the platform name parser `0x142be7ce7`, and the two platform enum-to-name tables `0x144406017` and `0x1444061b3`. Only three of the eleven belong to the engine dedicated path.

Image-wide, a regex sweep for `[Dd][Ee][Dd][Ii][Cc][Aa][Tt][Ee][Dd]` returns exactly **57** distinct NUL-delimited strings, all referenced, zero orphans. Classification: **9** engine dedicated path (`0x14470e578`, `0x144879760`, `0x1448acbc0`, `0x144ed0118`, plus the five settings field names `0x1448adbc0`, `0x144a695c0`, `0x144dfa868`, `0x144e4b0d8`, `0x144e4b110`), 4 GPU telemetry, 2 raster-node enum names, and **42** Blaze GameManager RPC/error/TDF names. Only 9 are worth looking at again.

---

## 5. The command line

### The getter and the real scanner

`FUN_1413aa1d0(const char* name, defaultValue, int* cursor)` calls `0x14091de60` to get the argv block `&DAT_1457a2260` into RCX, shuffles RCX/RDX/R8 into RDX/R8/R9, and ends in `jmp 0x14091dcc0` at `0x1413aa208`.

`FUN_14091dcc0(argvBlock, name, default, cursor)` walks the block as `{int argc at +0; entries at stride 16, char* at each}`. A token matches when `strchr(&DAT_144794a3c, token[0])` is non-NULL or `token[0] == '+'`, AND `FUN_1420a34d0(token+1, name) == 0`. `DAT_144794a3c` holds `2d 96 00 00 2d 00 00 00`, so the separator set is `{'-', 0x96}` (0x96 is the CP1252 en dash).

Correction on the value test: the earlier rule, "the next entry does not start with a separator", is **wrong**. The actual test is `**(char**)(next entry) != *pcVar1`, comparing the next entry's first character against **the matched token's own first character**. So `+foo -bar` returns `-bar` as the value of `+foo`, while `-foo -bar` treats `-foo` as a bare flag. Three return paths: the next entry (value), the matched token itself (bare flag, non-NULL), or the caller's default. When `cursor` is non-NULL it receives the matched index, or -1.

### The `-dedicated` switch

`FUN_143016310`, app vtable slot `+0x88` in all three app vtables (`0x144ecfd48`, `0x14470d6a0`, `0x14470d888`). It reads `"dedicated"` (`0x144ed0118`), stores the boolean to `app+0x39` at `0x143016332`, and tail-jumps into the platform setter with ECX = 0. It has zero direct call sites; it is only reached through the vtable.

**Every access to `app+0x39` in the whole image**, enumerated by a byte-pattern scan for mod=01, rm!=4, disp8=0x39 over opcodes `0f b6` / `0f be` / `8a` / `88` / `80` / `f6` / `38` / `3a` / `c6` / `84` / `0f 95`, each hit re-decoded with REX backtracking:

| Address | What |
| --- | --- |
| `0x1507cba65` | init to 0 in the App ctor (`mov byte [rbx+0x39],0`) |
| `0x143016332` | the only write, from the switch |
| `0x143015bed` | read in Init `FUN_143015940`, packed into a 2-byte `{isServer, isDedicated}` local |
| `0x143017605` | read in `FUN_143017510`, packed into the createGame descriptor at `+0x26` |

Scans over `0x140358000`-`0x140364000` (0 hits), `0x143014000`-`0x14301b000` (3 hits), `0x1507cb000`-`0x1507cc000` (1 hit) and `0x147460000`-`0x1474a0000` (2 byte patterns that fail to decode as instructions) account for all four. **Nothing else in the image reads the byte, and both reads happen once during Init, so poking `app+0x39` after startup changes nothing.**

What `-dedicated` actually buys you:

1. `FUN_143015940` packs it into a 2-byte pair passed to slot `+0x180` (module list builder) and slot `+0x68`. Exactly **one** of 235 module factories branches on it: `FUN_14c9e5790` is `if (pair[0]==0 && pair[1]==0) { allocate a 0x10-byte module with vtable 0x1449330c8 } return NULL;`, so setting isDedicated removes that one module and its 0x160-byte singleton (`DAT_145e42928`, ctor `0x141d642f0` with vtable `0x144933080`, four references: `0x141d623a6`, `0x141d623b2`, `0x141d64390`, `0x141d67883`).
2. `FUN_143017510` packs it into the createGame descriptor at `+0x26`, which reaches ServerManager as `+0xcc` (copied from `param_2+0x2e` at `0x142567ef0`) and gates the whole dedicated block in `FUN_142567e40`.
3. Via game slot 1: game slot 1 is `FUN_14035e600` = `jmp 0x14747b3e0`, whose body reads `init+0x26` twice, once into `FUN_1425fffc0` as its third argument and once into `0x142576400` (a thunk to `0x14e927d20` that ignores the parameter). In `FUN_1425fffc0` the flag's whole effect is `if (dedicated) FUN_1422ae7b0(*(u32*)(GameSettingsObject + 0x18))`, and `FUN_1422ae7b0` is `mov dword [rip+0x3be3402], ecx; ret`, writing `0x145e91bb8`. That global has exactly three references: two writes (`0x1422ae7b2` and `0x14023dd6b`, the latter storing `FUN_14139e220(0)` as the default) and one reader at `0x14d800920` inside `0x14d8008d0`, which fetches EntitySettings (record `0x145e9a680`) field `+0x40` and substitutes the global before calling `0x1422b5320` **only when that field equals 12**. What that call does remains unchased.

`-dedicated` stops short of the mode factory. Both `FUN_140360c90` and each factory copy ignore `app+0x39`.

Only five of the 235 module factories read the dedicated byte at all: `0x14c9e5790` (branches, above), `0x1489bcbb0` (stores it at module+0x11, vtable `0x144773c68`), `0x150c9a600` (stores at +0x19, vtable `0x144eeacf8`), `0x150cf1740` (gated on isServer only, stores at +0x11, vtable `0x144eecc30`), and `0x14e85e330` (passes it to `0x1425aef00`, whose prologue overwrites ecx at `0x1425aef15` without reading it: a confirmed dead read). Thirteen more read only `pair[0]` (isServer).

### The complete switch surface: 63 switches, four entry points

Reproduced independently three times by rel32 scan plus backward capstone decode to the defining `lea rcx/rdx,[rip+d]`, with every target dereferenced to a NUL-terminated ASCII string.

**Through `FUN_1413aa1d0`, 54 call sites, 45 distinct names:**

`alwaysOnTop`, `branch`, `databaseId`, `DataDog.MetricTags`, `dedicated`, `DiceOnline.LogLevel`, `disableBugSentryExceptionHandler` (x2), `disableExceptionHandler`, `dynamicOnlineConfig`, `editor` (x2), `flurrySync`, `hideModalDialogs`, `instanceName`, `Lando.MetricTags`, `LCU.ManualMode`, `LCU.ManualVersion`, `LCU.RootOverride` (x2), `listen`, `localizedTitle`, `memtrack`, `mountLocalDir`, `name`, `noBorder`, `noHeartbeat`, `noResize`, `noTaskbar`, `platform`, `playtestId` (x2), `production` (x5), `QV.BrokerCaCert`, `QV.BrokerEnabled`, `QV.BrokerHost`, `QV.BrokerPassword`, `QV.BrokerPort`, `QV.BrokerUsername`, `QV.Enable`, `saveGame`, `server` (x2), `serverDeploymentId`, `serverInstancePath`, `single`, `startpoint`, `startupDebugSpin`, `startWithScreenRenderDisabled`, `super`.

**Directly through `FUN_14091dcc0`, 15 call sites, 15 distinct:** `stompArenas`, `noSmallBlockArenas`, `protocolVersion`, `host`, `spreadhost`, `hostUser`, `hostUserDomain`, `url`, `maxProcessorCount`, `minProcessorCount`, `minFreeProcessorCount`, `minUnusedProcessorCount`, `dataPath`, `sessionId`, `InitialDSubLevel`. (Earlier "16 sites" is wrong; the 16th reference is the wrapper's own tail `jmp` at `0x1413aa208`, which a scan confirmed is the only `E9` into it.)

**Through the has-switch predicate `FUN_14091def0`:** `stomp`, `nocoredump`.

**Injected by the engine, never read as a switch:** `loadPlatformGameCfg`.

**Total 63. Anything outside this list does nothing in this binary.**

### Notable call sites

| Switch | Site | What it does |
| --- | --- | --- |
| `dedicated` | `0x143016325` | `app+0x39`, then pins platform to 0 |
| `editor` | `0x14035e3bc` | slot `+0x180`: if set, selects alternate module enumerator14035cbf0 (37 factory calls) |
| `editor` | `0x14301762e` | selects app vtable `+0x140` instead of `+0x138` for createGame |
| `platform` | `0x14035edc0` | **result discarded** |
| `server` | `0x1507e208a`, `0x14301895e` | **result discarded at both** |
| `single` | `0x1507e24e0` | **result discarded**; it does not control the mutex |
| `serverInstancePath` | `0x14035ee10` | copied into ServerSettings+0x28, isServer branch only |
| `listen` | `0x142575d12` | host/port/port-range for the bind |
| `name` | `0x14256820b` | overwrites ServerSettings+0x30 |
| `saveGame` | `0x14256835e` | `thunk_FUN_142585fe0(0x1456fedc8, value, levelSetup, 0)` |
| `startpoint` | `0x1425fffe9` | GameSettings+0x40 (StartPoint) |
| `InitialDSubLevel` | `0x14ec3812c` | level name, with GameSettings+0x58 as the default |
| `instanceName` | `0x140806371` | the window class name, default "Frostbite" (`0x14470e678`) |
| `startWithScreenRenderDisabled` | `0x142d3e52d` | clears RenderDevice+0x9f, DX11 path only |
| `noBorder`/`noResize`/`noTaskbar`/`alwaysOnTop` | `0x1488efc74`/`9b`/`bb`/`db` | Win32 style bits only |
| `mountLocalDir` | `0x143016d4a` | inside `FUN_143016c90` (slot `+0x98`), result discarded; **not** `FUN_143016da0` |
| `databaseId`/`branch` | `0x143016340` body | stored at app+0x28/+0x30; branch tested for `".Debug"` |

Correction on the debug substring: the bytes at `0x144ed00a4` are `2e 44 65 62 75 67 00`, i.e. `".Debug"` with a leading period. Ghidra's label `s__Debug_144ed00a4` mangles the `.` to `_`, and earlier writeups took the label rather than the bytes. The surrounding pool reads `initJob\0databaseId\0\0.Debug\0\0\0\0\0\0mainJob\0shutdown`.

### Runtime switch injection

`FUN_14091b4e0(argvBlock, name, valueOrNull)` guards on `FUN_14091def0(argvBlock, name)` and returns if already present; otherwise it builds the token by copying the 1-character literal at `0x144794a40` (`'-'`, followed by NUL at `0x144794a41`, which is why the copy loop emits exactly one character), appends the name via `FUN_14091b6f0`, pushes it with `thunk_FUN_148e6b1b0`, and pushes the value as a second token when non-zero. `FUN_14091b440(argvBlock, commandLine, dropFirst)` tokenizes a whole command line and appends.

The engine uses the injector on itself exactly once: `FUN_143018870` calls `FUN_14091b4e0(argv, "loadPlatformGameCfg", 0x14474773c /* "true" */)` at `0x1430188af`.

---

## 6. Settings that mention dedicated

Five reflected fields contain "Dedicated". Each name string has exactly one code reference (its registration) and one data reference (its descriptor).

| Field | Class, record | Offset | Readers |
| --- | --- | --- | --- |
| `DedicatedServerSleepInMsDuringLoading` | SimulationTimeSettings `0x145dadb90` | +0x34 | **one**, `0x14035e2e8` |
| `DedicatedServerCpu` | ServerSettings `0x145f432c0` | **+0x11c** (see below) | **one**, `0x142567ff9` |
| `DedicatedServerMaxSendJobCount` | NetworkCoreSettings `0x145fb38f0` | +0x30 | **none** |
| `DedicatedServerMaxReceiveJobCount` | NetworkCoreSettings `0x145fb38f0` | +0x2c | **none** |
| `DedicatedServerRunParallelSingleStepControllables` | ServerGameSettings `0x145edf5c0` | +0x7d | **none** |

### The three dead ones

`NetworkCoreSettings` record `0x145fb38f0` has 9 getter call sites, all 9 caching to the global `0x145fb1bd0`, no second global and no uncached site, so a forward trace from every read seed of that global is a complete enumeration. The only offsets any code touches are **+0x24** MaxPreTransmitJobCount (five sites: `0x142a0a1fa`, `0x142a0add1`, `0x142a1b7b0`, `0x142a2174a`, `0x142a4dd40`), **+0x28** MoveRedundancyCount (`0x142a477fb`), and **+0x38** ServerMaxReceiveJobCount (`0x1429ffe55`, `cmp dword [rax+0x38],1` in `FUN_1429ffc60`). So `+0x2c`, `+0x30`, `+0x34` (ServerMaxSendJobCount) and `+0x3c` (ConnectionManagerReceiveUseJobs) are all dead.

`ServerGameSettings` record `0x145edf5c0` has 10 sites, all 10 caching to `0x145be4058`. The only offsets touched are 0x48, 0x64, 0x68, 0x6c, 0x7f, 0x88, 0x8e. `+0x7d` never appears. The single-step loop `FUN_14243f6a0` reads MaxSingleStepsPerFrame at `+0x68` (`0x14243f72a` / `0x14243f72d`) and nothing else.

**Writing any of these five fields in the retail image changes nothing. Recorded so nobody chases it again.**

### `DedicatedServerSleepInMsDuringLoading`

Read at `0x14035e2e8` inside `FUN_14035e210`, game vtable slot 23 (`+0xb8`), identical in both game vtables (`0x14470dad0` and `0x14470e2d8`). Disassembly at `0x14035e2e1`: `mov rax,[rip+0x53fbff0]` (the SimulationTimeSettings cache `0x14575a2d8`), `movsxd rbx,dword [rax+0x34]`, `call 0x143dd0f70`, `imul rcx,rbx,0xf4240`, `mov [rdi+0x10],rcx`. So it is milliseconds converted to nanoseconds.

The function fills a descriptor: `out[0]` = mode, `out[1]` = `(uint)((host+0x144 ? 0.0f : 1.0f) * TimeScale)` with TimeScale at `+0x30` and the 1.0f constant at `0x14470e698`, `out[2]` = MaxVirtualTicks (`+0x3c`, 0 promoted to 1), `out+0x10` = the sleep in ns.

**Sleep mode (`out[0] = 0`) is chosen when `host+0xf0 == 0` AND (`host+0x108 == 0` OR the byte at `*(host+0x108)+0xc8` OR `+0xc9` is set).** Otherwise `out[0]` defaults to 2. The setting only widens the sleep between simulation ticks while loading; **it does not choose the sleep mode**. The mode comes from `host+0xf0` / `host+0x108`, which is where to look to make the server idle instead of spin.

Caller: `0x14035a030`, `mov rax,[rdi] / lea rdx,[rsp+0x20] / mov rcx,rdi / call qword [rax+0xb8]`.

### `DedicatedServerCpu` and the corrupt settings dump

**`data/settings_layout.txt` is corrupt for ServerSettings.** The block at line 2151 declares 43 fields; every offset column is x86 opcode bytes (`InstancePath at +0x6c89 type=5718247489481024`, `DebrisClusterEnabled at +0x4832 type=53ff385e8b48e98b`, `DedicatedServerCpu at +0x0f44 type=d3af0fce8b4dc3af`), and indices 10 to 14 have blank names. **Derive ServerSettings field names and offsets from somewhere else, and distrust the record header dump too** (record+0x08 points at `0x145f437f8`, a doubly-linked node chain, rather than a field array).

**Use the in-image member table instead.** ServerSettings has a real descriptor table at **`0x146a4c640`**, 43 entries of 16 bytes, format `{u32 nameHash, u16 flags, u16 offset, u64 typeRecord}` indexed by field index, with the name chain at `0x145f43338`..`0x145f437d8`, stride 0x20, format `{u64 namePtr, u64 prev, u64 ownerRecord, u64 index}`. All 38 named indices were read byte for byte and match. Highlights: **DedicatedServerCpu = index 27, offset 0x11c, type `0x145fe5380`**; ShutdownSettings = index 42, offset 0xf8, type `0x145f43918` (whose sub-fields Enabled / ShutdownOnZeroPlayers / GracefulShutdownTimeSeconds / TerminateShutdownTimeSeconds were found by scanning for owner == `0x145f43918`). The five unnamed indices are real rows: 10 -> 0x131, 11 -> 0x132, 12 -> 0x140, 13 -> 0x0a0 (type `0x145dabb00`), 14 -> 0x048 (type `0x145dabb00`).

Cross-checked three ways: the name chain's index field selects exactly the descriptor row whose offset matches the using code; `FUN_14035ec90` writes `+0x28` right after reading `serverInstancePath` (index 0 InstancePath); `FUN_142567e40` writes `+0x30` from `-name` (index 30 ServerName); and `0x142567ff9` reads `+0x11c` under the dedicated gate (index 27).

The single reader of `+0x11c`: disassembly at `0x142567fec` is `cmp byte [rdi+0xcc],r13b / jz 0x14256807b / mov esi,dword [rax+0x11c] / cmp esi,-1 / jz 0x14256802d / call 0x1413a9d40 / ... / call 0x14091f410`. `0x1413a9d40` thunks to `FUN_1420e9980`, which `GetProcAddress`es `GetCurrentProcessorNumber` from `KERNEL32.DLL` and caches it per-thread. `0x14091f410` thunks to `0x148e821c0` -> `FUN_1420ea830` -> `FUN_1420ea770`, whose tail is `(*DAT_1446658a0)(threadHandle, processAffinityMask & requestedMask)` after `GetSystemInfo` / `GetCurrentThread` / `GetProcessAffinityMask`, i.e. `SetThreadAffinityMask`.

**The fallback is dead code.** `0x148e821c0` is literally `sub rsp,0x28 / mov ecx,ecx / call 0x1420ea830 / mov al,1 / add rsp,0x28 / ret`. AL is hardcoded to 1, so the `test al,al / jnz` at `0x142568022` always jumps over the "pin to current CPU" fallback at `0x142568026`. The real `SetThreadAffinityMask` result is discarded inside the void `FUN_1420ea770`, so a bad value fails silently.

**This pins one thread once, at ServerManager construction, and only when the dedicated byte is already set. It will not make the process headless.**

### The other settings globals

All follow the `if (g == 0) g = FUN_1413915f0(DAT_145d65140, record)` idiom. Reading the global is cheaper and safer than calling the getter.

| Class | Record | Cached global |
| --- | --- | --- |
| ServerSettings | `0x145f432c0` | `0x14575a2e0` (30 sites, 1 global, 0 uncached) |
| GameSettings | `0x145f4d7c0` | `0x14575a2b8` (68 sites, 1 global, 2 uncached) |
| NetworkSettings | `0x145f509b0` | `0x14575a2c8` |
| GameRenderSettings | `0x145fed6c0` | `0x14575a2d0` (plus **7 uncached sites**) |
| SimulationTimeSettings | `0x145dadb90` | `0x14575a2d8` (plus **5 uncached sites**) |
| NetworkCoreSettings | `0x145fb38f0` | `0x145fb1bd0` |
| ServerGameSettings | `0x145edf5c0` | `0x145be4058` |
| WindowSettings | `0x14577f700` | `0x145780700` |

**The rule "each class has exactly one lazily-filled global" is false in general** and every "exactly one reader" argument that rests on it needs checking. It holds for ServerSettings, NetworkCoreSettings and ServerGameSettings. It fails for SimulationTimeSettings (uncached at `0x14132aad0`, `0x14132bbf7`, `0x1432c3f09`, `0x1432c4052`, `0x1432c4068`) and GameRenderSettings (uncached at `0x142c5c677`, `0x142c697c2`, `0x142cce2d9`, `0x142cce2fa`, `0x142ccfc1f`, `0x142ccfc3f`). There is no second GameSettings global; `0x145fb5970` reads as 0 in the live capture.

### ServerSettings switches that do something

- `ServerSettings+0x136` (ThreadingEnable, by position): `FUN_14035f1c0`, game vtable slot `+0x188` on both derived app tables, is `cmp byte [rcx+0x38],0 / je return-0`; fetch ServerSettings; `cmp byte [rax+0x136],0 / jne return-0`; else return 1. In Init, a 0 return makes the init continue as a job named `"initJob"` (`0x144ed0090`) through `FUN_1427454e0` / `FUN_142746fd0` / `FUN_142749b70`; a 1 return makes Init call `FUN_140359060` (a no-op) and then app slot `+0x80` (createGame) **inline on the calling thread**.
- `ServerSettings+0x28` (InstancePath): written from `-serverInstancePath` in `FUN_14035ec90`, isServer branch only.
- `ServerSettings+0x30` (ServerName): written from `-name` at `0x14256820b`, defaulting to the current value or `thunk_FUN_14b81f4b0()` (the machine name).
- `ServerSettings+0x118`/`+0x11c` region also holds the listen host/port that `FUN_142575c00` fills at `server+0x118`/`+0x120`/`+0x124`.

### `NetworkSettings` for the bind

`+0x40` ServerPort, `+0x87` IncrementServerPortOnFail (both intact in the dump). `FUN_142575c00` reads `-listen` with an empty default (`0x14470d5c9`), splits on `':'` then `'-'`, and with no port given uses ServerPort with an attempt count of 0x10. The retry loop is `if ((IncrementServerPortOnFail == 0) || (port = port + 1, attempts >> 1 <= n)) sleep(100)`. With the flag set, the port increments on every failure and it also starts sleeping once past half the budget; with it clear, the port never changes and it sleeps every time. On exhaustion it executes **`int3`**, so a wrong bind kills the process rather than returning an error.

Correction: the `"127.0.0.1"` substitution (`0x1447f85c0`) is gated on `(this+0xcb != 0) || (arg+0x2d != 0)`, where `this+0xcb` was copied from `arg+0x2c`. The dedicated flag `this+0xcc` is a separate byte that is only copied into the outgoing session struct at `+0x01` and `+0x30`.

### `GameSettings` for the level

`+0x40` StartPoint (written by `-startpoint`), `+0x58` InitialDSubLevel (the default for the `-InitialDSubLevel` scan), `+0x90` DefaultLayerInclusion (fed to `FUN_1425fa7e0`). `FUN_14ec37fc0` also has an alternate source pair at `+0x60`/`+0x88`, used when `thunk_FUN_150255a70(0)` returns true.

`GameSettings+0x18` is **not** a reflected field (the class has 30 fields, lowest listed offset `+0x40`). It is written by `FUN_14035ec90` on the client branch as `FUN_14139e220(0)`, clamped by `FUN_14035ea20` on the isServer branch (1 or 2 become 1; 0, 8 or 10 become 0; anything else untouched), and read by `FUN_1425fffc0` under the dedicated flag to feed `0x145e91bb8`. Calling it "the platform enum" is **UNPROVEN and probably wrong**: the mapping reads badly against `FUN_14b73d6b0`'s numbering, and the function logs a key called `"PlatformMode"` which may be a different enum entirely. Treat the rewrite as a fact and the name as a guess.

---

## 7. The window and the graphics device

These are **two separate objects on two separate paths**, which is why the earlier live experiment halved CPU and left both alive.

### The window

**`FUN_1408061a0` is `Win32Window::create` and holds the only `CreateWindowExW` call site in the image.** A rip-relative scan of the whole 310MB dump for references to the IAT slot `0x144665c90` returns exactly one hit, `0x1408064e6`, `ff 15 a4 f7 e5 03`. The HWND store `mov [rdi+0x150], rbx` follows immediately.

Body order, fixed: read the WindowSettings global -> compute `bVar2` from Hidden/Minimized -> optional `EnumDisplaySettings` for FullscreenAutoSize and AutoSize -> resolve the class name -> `RegisterClassExW` (`0x144665c98`) -> `CreateWindowExW` -> store HWND.

WNDCLASSEXW is built on the stack: `cbSize = 0x50`, `lpfnWndProc = 0x140807790` at +8, `cbWndExtra = 0x80`, `hInstance = (0x1446653a8)(0)` at +0x18, `hIcon = (0x144665ec0)(hInst, 0x7f00)`, `hCursor = (0x144665ec8)(0, 0x7f00)`, `hbrBackground = window+0x180`, `lpszMenuName = 0`, `lpszClassName = the -instanceName string`, `hIconSm = 0`. On a zero ATOM it accepts `GetLastError() == 0x582` and otherwise calls `0x144665ca0` and jumps to cleanup at `0x140806618`.

`CreateWindowExW` args: `dwExStyle` from `window+0x18c`, class name, window name, `dwStyle` from `window+0x188`, X, Y, nWidth, nHeight, `hWndParent` from `window+0x190`, `hMenu = 0`, hInstance, `lpParam = 0`. On a NULL HWND it calls vtable `+0x68`.

**There is no settings flag and no switch on this path.** It is a patch target only.

`create` is slot `+0x20` in both window vtables, confirmed by scanning the dump for the absolute qword `0x1408061a0`: exactly two hits, `0x144773820` and `0x144eb3188`.

Corrected vtable dumps (an earlier writeup was shifted by 0x10 throughout):

- `Win32Window` `0x144773800`: `+0x00 = 0x1408067f0`, `+0x08 = 0x140805430`, `+0x10 = 0x14035a900`, `+0x18 = 0x1407fac60`, `+0x20 = 0x1408061a0`, `+0x28 = 0x140807500`, `+0x30 = 0x1408074d0`, `+0x38 = 0x140807410`.
- `Win32RenderWindow` `0x144eb3168`: `+0x00 = 0x142e40b10`, `+0x08 = 0x142e3d660`, then `+0x10` through `+0x30` identical.

Object fields: `+0x150` HWND, `+0x158`/`+0x15c` size hints, `+0x180` hbrBackground, `+0x188` dwStyle, `+0x18c` dwExStyle, `+0x190` hWndParent. Reflection strings: `0x144773678` "Win32Window", `0x144773690` "WindowSettings", `0x144eb3150` "Win32RenderWindow".

Constructors: `FUN_1488efc30` installs `0x144773800`, zeroes `+0x188`/`+0x190`, sets `hbrBackground = GetStockObject(0x12)` through `_DAT_15285ab08`, and applies four switches: `-noBorder` **stores** (rather than ORs) `0x80000000` (WS_POPUP) into `+0x188`; `-noResize` ANDs `+0x188` with `0xfff8ffff`; `-noTaskbar` ORs `0x80` (WS_EX_TOOLWINDOW) into `+0x18c`; `-alwaysOnTop` ORs `8` (WS_EX_TOPMOST) into `+0x18c`. There is no fifth branch and no early return. `FUN_142e40d20` calls it, installs `0x144eb3168`, ORs `0x00cf0000` (WS_OVERLAPPEDWINDOW) into `+0x188`, and replaces hbrBackground with `GetStockObject(4)` through `DAT_1446651a0` (a **different** indirect slot from the base ctor's).

`FUN_142e40d20` is referenced from `0x146949e10`, which sits in the runtime-type-record range. (An earlier claim that it is referenced from `0x1402f2e68` is wrong: that address is the displacement field inside `lea rax,[rip + 0x2b4deb4]` at `0x1402f2e65`.)

**None of these switches prevents `CreateWindowExW`.**

### WindowSettings

Record `0x14577f700`, global `0x145780700`. Fields confirmed against `data/settings_layout.txt` lines 103 to 117: PosX +0x20, PosY +0x24, Width +0x28, Height +0x2c, HibernateOnClose +0x30, FirstHWNDIsMinimized +0x31, EnableEscape +0x32, DisableIME +0x33, EnableInputOnActivate +0x34, AllowWindowsLargerThanDesktop +0x35, AutoSize +0x36, Minimized +0x37, Hidden +0x38, FullscreenAutoSize +0x39, StartFocused +0x3a.

Readers, from a rip-relative scan giving 44 raw displacement hits: `0x1408061fc` (reads +0x38/+0x37 then +0x36/+0x39/+0x35/+0x3a), `0x140806e84` (writes +0x31 = 0), `0x140806ee2` (writes +0x31 = 1), `0x14080784d` (+0x33), `0x14271f89e` and `0x142728c93` (+0x34), `0x142ef925d` and `0x14301aabd` (+0x31), `0x140806f9b` (loads the global then `GetWindowLongPtrW(window+0x150, GWL_STYLE)`), plus three an earlier "complete" list missed: `0x140d3f432` (`cmp byte [rax+0x31],0`), `0x142d6608d` (`cmp byte [rax+0x31],r14b`, inside the renderer), and `0x1507d25b3`/`0x1507d25c5` (Width and Height).

**Hidden (+0x38) or Minimized (+0x37) is the only WindowSettings switch that removes a visible window, and it leaves the window itself in place.** The test at `0x14080620b` is `cmp byte [r14+0x38],0 / jne set / cmp byte [r14+0x37],0 / jne set / xor r12b,r12b`. When `r12b` is set: SWP flags get `|0x10`, and the monitor-enumeration callback `0x140804ca0` (dispatched through `0x144665d10` at `0x140806566`) is skipped; then `test r12b,r12b / jne 0x1408065bb` skips `ShowWindow` (`0x144665c80`, arg 1 when StartFocused else 4) and `SetFocus` (`0x144665c68`). Still unconditional: `RegisterClassExW`, `CreateWindowExW`, the HWND store, `UpdateWindow` (`0x144665c50`), and `SetTimer(hwnd, 1, 1000, 0)` (`0x144665c58`, `mov r8d,0x3e8`). **It buys an invisible window, not a windowless process.**

### The message pump

`FUN_140806a80`, sole caller `0x143018a44` inside `FUN_143018870`, on the **process main thread**. A `GetMessageW` (`0x144665ce0`) loop with `TranslateMessage` (`0x144665cd8`) and `DispatchMessageW` (`0x144665cc8`). It stores `GetCurrentThreadId` (`0x144665418`) into `_DAT_1457800f0` and passes it to `FUN_1413abad0`. It returns `msg.wParam` on message 0x12 (WM_QUIT), and for 0xfe/0xff drains a raw-input buffer through `0x144665e90` into `&DAT_145780100` in 0x600-byte chunks, dispatching each batch through `0x144665cd0`. There is also a `MSG.hwnd == 0 && message == 0x8007` case calling vtable `+0x20` on the wParam pointer.

`FUN_143018870` spawns the `"MainLoop"` thread (`FUN_14091aef0` with entry `FUN_14301a2f0`, name string `0x144ecff58`) and only then calls the pump, so **the process main thread pumps OS messages while MainLoop runs app initialization/ticking; game initialization can additionally use initJob and simulation has its own thread**.

### The graphics device

The display manager constructor is `FUN_142d3dfb0`. It is reached **only** by a tail `jmp` at `0x142d4d3c4` at the end of a DX11 factory, and the address `0x142d3dfb0` appears in **no data table anywhere in the dump**, so it cannot be reached through a vtable.

It fetches its config object **by section name**, not by record: `thunk_FUN_14b77d280(DAT_145d65140, &DAT_14481ba98)` then `FUN_14138ed00(DAT_145d65140, &DAT_14481ba98, obj, 1, 0, &PTR_LAB_146060570, 1)`, where the bytes at `0x14481ba98` read `"RenderDevice"` and the object allocated is 0x158 bytes. It caches it at `this[0x31e]` (byte offset `+0x18F0`), publishes itself to `DAT_146058d00` and `DAT_146058d08`, and caches byte `+0xac` into `this+0xbd0`.

**Do not fetch this object with `FUN_1413915f0(DAT_145d65140, 0x145feb290)`.** The BaseDisplaySettings record `0x145feb290` has 61 code references and every one is inside the reflection registration block at `0x1444xxxxx`, none in `FUN_142d3dfb0`. Use the by-name getter `FUN_1413914e0(DAT_145d65140, 0x14481ba98)` or `DAT_146058d00[0x31e]`. Concrete records `Dx11DisplaySettings 0x146060570` and `Dx12DisplaySettings 0x146060860` are both registered under the same name.

The identification of `this[0x31e]` as BaseDisplaySettings rests on the `+0x9f` offset matching the reflection dump, not on a record reference. **Strongly supported, and short of proven.**

**`NullDriverEnable` (+0xad) is the real null-renderer switch, and it removes swap-chain creation outright.** Read sites: `0x142d4b898` and `0x142d4b990` (driver-type selection), `0x142d4f31c` and `0x142d4f449` (swap chain), `0x142d60552` and `0x142d60622` (resize). The decisive one is `0x142d4f449`: `cmp byte [rsi+0xad],0 / jne 0x142d4f672`, followed by `cmp qword [rdi+0x40],0 / jne 0x142d4f672`, and the block it guards contains `createSwapChain` and `MakeWindowAssociation`. Proof of scope: the assert string `0x144e9e040` ("m_renderer->createSwapChain(&swapChainDesc, &fullscreenDesc, m_hWnd, &m_swapChain.assignGet())") has exactly two references, `0x142d4f5b8` and `0x142d4f5e1`, both inside that guarded block. Correction: the earlier gate at `0x142d4f31c` has three conditions (`+0xad`, `this+0x40`, and a register `cl`), rather than two.

**`D3D12CreateDevice` ignores `NullDriverEnable`.** `FUN_142d7d290` has three device-creation paths: a vendor-extension path through `FUN_1439ae29f` when `renderer+0xaf8` and setting `+0x144` are both set; the plain path at `LAB_142d7d512`; and a WARP path under `WarpDriverEnable` (`+0x12e` on `DxDisplaySettings` record `0x14605ff40`) which does an `IDXGIFactory4::EnumWarpAdapter` first. The vendor path falls back to the plain one. The settings displacements touched in the whole function are `+0x16f`, `+0x13d`, `+0x133`, `+0x12e`, `+0x144`, `+0xae`, `+0x141`, `+0x130`, `+0x1e4`; **`+0xad` never appears**. Minimum feature level is 0xb000 or 0xc000 depending on `GameRenderSettings.EnableDx12FeatureLevel_12_0` (+0x16f), fetched by name through `FUN_1413914e0(mgr, "Render")`. Error string `"D3D12CreateDevice"` at `0x144ea4df0` has exactly one reference, `0x142d7da81`.

**So `NullDriverEnable` removes the swap chain but leaves the device.**

**`ScreenRenderEnable` (+0x9f)**: the only command-line writer is `if (getCmdLine("startWithScreenRenderDisabled")) *(u8*)(this[0x31e] + 0x9f) = 0;` (lea at `0x142d3e524`, call at `0x142d3e52d`, store at `0x142d3e53e`), and it lives in DX11-only code the DX12 path never enters, which is what makes the switch dead on a DX12 run. The field itself **is** read on the DX12 side. Candidate gate, **unproven**: `FUN_142d746c0` at `0x142d7472e` does `if ((*(longlong*)(param_1+0x228) != 0) && (*(char*)(*(longlong*)(DAT_146058f98 + 0x22f0) + 0x9f) == 0)) { param_1+0xc0 = param_1+0x208; param_1+0xb8 = param_1+0x210; }`, swapping the back buffer and its view for a pair of alternates. The holder `*(DAT_146058f98 + 0x22f0)` is a **different object** from the display manager's `this[0x31e]`, and nothing there names the BaseDisplaySettings record. Treat as a lead.

**`CreateMinimalWindow` (+0xa2)** shrinks the back buffer to 16x16 and never touches window creation. Both sites (`0x142d4f3cb`, `0x142d6052c`) are `cmp byte [rsi+0xa2],0 / je skip / mov dword [dst+0x60],0x10 / mov dword [dst+0x64],0x10`, forcing width and height to 16 before the swap-chain description is built. A third read is at `0x142ce6d73`. Nothing on the Win32Window path reads it, which is positively true because `FUN_1408061a0` reads WindowSettings rather than BaseDisplaySettings. A cheap way to shrink GPU work, useless for avoiding a window.

### `GameRenderSettings.Enable` (+0x16c)

Record `0x145fed6c0`, cached global `0x14575a2d0`. Its readers, from a corrected displacement scan (proximity-joined to every reference to the global and every getter call site, rather than relying on CC-padding function attribution) give twelve read/write sites: `0x14035e7a2`, `0x14035edfd` (**the engine's own write of 0**), `0x14035efd2`, `0x14035f042`, `0x140360d0f`, `0x140361541`, `0x142bd974a`, `0x14325a7a8`, `0x1435826e9`, `0x147487572`, `0x14d35350a`, `0x14fd88a4c`. `FUN_147487540` is a clean no-argument getter returning the byte in AL.

Three consumers matter:

1. **Render module creation, game vtable slot 12 (`+0x60`).** `FUN_14035efa0` (derived): `if (DAT_14575a2d0 == 0) DAT_14575a2d0 = FUN_1413915f0(...); uVar2 = DAT_145f53c90; if (*(char*)(DAT_14575a2d0+0x16c) != 0) { lVar1 = FUN_1409233c0(0xb0, DAT_145bbb0e8); uVar2 = 0; if (lVar1 != 0) uVar2 = thunk_FUN_1490efac0(lVar1); } DAT_145f53c90 = uVar2;`. `FUN_14035f010` (base) is identical with a 0xa0 allocation and `thunk_FUN_14e8804c0`. **With Enable clear the render module object is never allocated.** An early write can prevent this allocation. The historical late-write CPU observation does not establish that already-created objects were removed.
2. **Game init `FUN_14035e720` latches it.** It reads the byte **once** into a local at `0x14035e7a2`, walks the subsystem list calling vtable `+0xa0` on each with a pointer to that local, gates `if (latched != 0) (**(code**)(*this + 0x68))(this, engineCtx)`, then walks the list again calling `+0xa8`. The receiver here is the GAME: slot `+0x68 = 0x140361090` dispatches through render-module global `0x145f53c90`. App+0x68=140360db0 is a separate callback, previously conflated with this one. **Because the value is latched and broadcast at init, clearing `+0x16c` afterwards cannot undo that registration.** The separately appended app module with vtable144713d38 is not identified as the renderer by this evidence.
3. **Mode selection** reads it into `request+0x0b` at `0x140360d0f`, which as established cannot select Dedicated.

### `GameRenderSettings.NullRendererEnable` (+0x171) is dead

This settles the earlier live experiment where writing it did nothing: **the field is reflection-only and no engine code reads it.**

Two independent scans agree. (a) A corrected decoder that validates the disp32 field position through capstone operand detail and accepts trailing immediates finds 104 real instructions at displacement `0x171` out of 369 raw pattern occurrences; none falls within `0x300` of any of the 28 rip-relative references to `0x14575a2d0` or the 8 direct `FUN_1413915f0(mgr, 0x145fed6c0)` call sites. The positive control at `+0x16c` finds 11 such sites, so the method detects real readers. (b) A separate whole-image byte-access scan over mod=01 and mod=10 forms of `8A`/`88`/`38`/`84`/`80` and `0F B6`/`B7`/`BE` at displacement `0x171`, across all eight base registers and all REX prefixes, finds 125 raw sites, none within 1024 bytes after any of the 363 instructions referencing either the global or the record, at three window sizes (64, 256, 1024). The name string `0x144e7cc08` has exactly one reference, `0x144418cb4`, which is a data table.

Residual caveat, honestly stated: two of the uncached getter sites (`0x142c5c69b` -> `0x142c656c0` and `0x142cce319` -> `0x142cbce70`) pass the object pointer into a callee that was not followed, so "zero readers" is very strong rather than airtight. **Stop spending time on it.**

Note also that the first scan an earlier angle ran used a decoder that drops instructions carrying a trailing immediate, so it would have missed every `cmp byte [reg+0x171], 0`. The conclusion survives, for the right reason only after the redo.

### There is no hidden headless mode

A whole-image sweep for `eadless`, `oWindow`, `owindow`, `oRender`, `orender`, `ullRender`, `ullrender`, `creenRender`, `creenrender`, `RenderDisabled`, `renderdisabled`, `NoGpu`, `nogpu`, `NoGraphics`, `nographics`, `offscreen`, `OffScreen`, `Offscreen` returns exactly **32** distinct NUL-delimited strings, every one accounted for: render-pass enum names (`UIScreenRenderingPass_*` x5, `RimeScreenRenderingPass_*` x5), shader quad names (`screenRenderQuad2d/3d/Cube/Tex2d/PlusEyeVecTex2d/Tex4d`, `screenRenderTriTex4d`, `screenRenderer`), entity names (`BFUILegacyScreenRenderTargetEntity`, `RimeScreenRenderTargetEntity`, `RimeScreenRenderEntity`, `ScreenRenderTarget_`, `RealmReplication_ClientToRender`, `LocalIBLWaitForGiToRender`), texture names (`PunchHoleOffscreenTexture`, `ScopeVisionOffscreenTexture`, `ScopeVisionOffscreenOffsetScale`), `DeformerOffscreenPenalty`, `EAAC audiorenderer request`, the two reflection field names, and the one real switch.

A UTF-16LE sweep for `Dedicated`/`dedicated`/`DEDICATED` returns **zero** hits. A UTF-16LE sweep for `Server` returns exactly two: `u"\Server"` at `0x144ed0108` (the instance directory suffix, one reference, `0x143016ecb`) and a COM registration path at `0x144f8f2d0`. **There is no wide-character dedicated surface; do not sweep for one again.**

### The import table is stripped

PE headers at `e_lfanew 0xd8`, optional magic `0x20b`, 16 data directories, Import rva `0x12cc1242` size 0x28, IAT rva `0x12cc126a` size 0x18. **One descriptor and three IAT slots.** Byte searches across the full dump for `CreateWindowExW`, `RegisterClassExW`, `ShowWindow`, `DestroyWindow`, `PeekMessageW`, `GetProcAddress` and `DefWindowProcW` return zero hits in both ASCII and UTF-16. The `DAT_144665xxx` slots hold pointers into `0x6fffff4xxxxx`-`0x6fffffexxxxx`, outside the dump.

**Consequence: every `DAT_144665xxx` identity in this document is an inference from argument shape, and should be confirmed by one live `read` of each slot.** Corroborating shapes: WNDCLASSEXW `cbSize 0x50` at `0x144665c98`; `SetTimer`'s literal `0x3e8` at `0x144665c58`; `EnumDisplaySettings`' devmode `dmSize 0x9c` at `0x144665d20`; `GetVersionEx`'s `0x94` at `0x144665388`; HKLM `0x80000002` with KEY_READ `0x20019` at `0x144665060`; `GlobalMemoryStatusEx` `dwLength 0x40` at `0x144665538`. `FUN_143018870` also calls `DAT_144665e28` with `(0x3b,8,ptr)`, `(0x35,8,ptr)`, `(0x33,0x18,ptr)`, `(0x5d,val,0)` and `(0x11,1,0)`, which is `SystemParametersInfo` with the right struct sizes, and `uVar5 = (*DAT_144665518)(); (*DAT_144665610)(uVar5,0xf);` which is `GetCurrentThread` / `SetThreadPriority(THREAD_PRIORITY_TIME_CRITICAL)`. The `0x144666000` / `0x144666098` pair resolves live to adjacent winmm addresses.

### What the engine itself does instead, when isServer is set

**`FUN_14035ec90`, app vtable slot `+0xc8` region (`0x14470d6e0`), is the engine's own "no rendering" switch.**

```
if (*(char*)(this+0x38) == 0) { *(u32*)(GameSettings+0x18) = FUN_14139e220(0); }
else { g = FUN_1413915f0(mgr, 0x145fed6c0); *(u8*)(g+0x16c) = 0;
       if ((p = getCmdLine("serverInstancePath")) != 0) copy p into ServerSettings+0x28; }
```

The store instruction is at `0x14035edfd` (`c6 80 6c 01 00 00 00`, `mov byte [rax+0x16c],0`); `0x14035edf6` is the preceding load of the global. Immediately before the branch, at `0x14035edc0`, it calls `FUN_1413aa1d0("platform", 0, 0)` and **throws the result away**.

**The whole function is gated on an earlier virtual call.** `0x14035ec90` first does `call 0x143015df0` (the base-class slot) at `0x14035ecb7`, then `test al,al / je 0x14035eeec`, skipping the entire body. `FUN_143015df0` returns the byte produced by virtual slot `+0xe8`, so this early-out is real. Init itself then requires the slot to return non-zero before it will run slots `0xd8`, `0xe0`, `0xa8`, `0xb8`, `0xf8`, `0x100`, `0x180`, `0x68`, `0x90` or the phase-5/6 work.

`FUN_14035ea20` (the wrapper that calls `FUN_14035ec90` first) does **not** contain the Enable store; its own isServer branch clamps `GameSettings+0x18`. Keep the two apart.

**Other isServer consequences**, from a resynchronising capstone sweep of `0x140358000`-`0x140364000`, `0x143014000`-`0x14301b000` and `0x1507cb000`-`0x1507e3000` for byte-sized accesses at disp8 0x38:

- `FUN_143017510` at `0x143017584`: `if ((char)param_1[7] == '\0') (**(code**)(*param_1 + 0x28))(param_1);`. Slot `+0x28 = FUN_143015840 = FUN_142e80270(&DAT_14480c0c8, 0, 1)` is **skipped entirely** when isServer is set.
- **`FUN_14301a450`, app vtable slot `+0x20`, the per-frame tick**, at `0x14301a70a`: `if ((char)param_1[7] != '\0') { (**(code**)(*(longlong*)param_1[0xb] + 0x20))(); goto past_pacing; }`. When isServer is set the tick drives `app[0xb]` (the 0x240 game object) directly and **jumps over the entire client frame-pacing block**, which is the `app[0xd8] += 2000000 / 10000000` deadline top-up and the `FUN_14139df10` wait.
- `FUN_143018030`: `if ((char)param_1[7] != '\0') { *(int*)(cfg+0x28) -= 1; }`, one fewer core than `maxProcessorCount`.
- `FUN_143016530`: passes `((char)param_1[7] != 0)` as the 4th argument to telemetry init `thunk_FUN_14b7f8640`.
- `FUN_14035f080` (slot `+0x108` on the derived app) reads `+0x38` at `0x14035f090` and calls `[rax+0x188]` at `0x14035f094`; `FUN_1430176c0` (slot `+0x108` on base/D1) reads it twice and passes it to `FUN_1413b69d0`.
- **`FUN_143016da0`, application slot `+0xa8`, is the filesystem fork**, gated on `+0x38` and **not** on `+0x39`. Client path: mounts `/user_profile` (`0x144ed01b0`) and `/user_localappdata` (`0x144ed01c0`), creates `<profile>\Screenshots` mounted as `/screenshots` (`0x144ed01f8`), resolves `%TEMP%` and mounts `<temp>\<app>` as `/temp` (`0x144ed01a4`), creates `<profile>\CrashDumps` as `/crash_dumps` (`0x1448af988`). Server path: mounts `thunk_FUN_14333b140()` as `/server/common` (`0x144ed0170`); builds the instance directory from vtable `+0x1d0` if that returns a non-empty override, else base + `u"\Server"` (`0x144ed0108`); mounts it as `/server/instance` (`0x144ed0180`); creates `<instance>\Logs` (`0x144ed0198`); and mounts the instance directory as **both** `/temp` and `/crash_dumps`. No Screenshots, no user_profile, no user_localappdata. Each of those four server strings has exactly one code reference, all inside this function.

The full boot order, from base Init `FUN_143015940` (called by actual app slot `+0x18 = 0x14035e430`), with the vtable slots of `0x14470d800` read from the image: `+0x1d8`, `+0x88` (**-dedicated**), `+0x78` (databaseId/branch/.Debug), `+0x98` (mountLocalDir), `+0xa0`, `+0xc0`, `+0x110`, `+0xb0`, `+0xd0`, `+0xc8` (= `0x14035ea20` -> `0x14035ec90`, **the renderer kill**, and its boolean return gates everything after), `+0xd8`, `+0xe0`, `-disableExceptionHandler` -> `FUN_1413cd6f0(0)`, `+0xa8`, `+0xb8`, `+0xf8`, `+0x100`, then it loads `+0x38`/`+0x39` into the pair and calls `+0x180` (module list), appends into `ctx[0x12]`, calls `+0x68` with the same pair, sets `ctx+0x80 = 1`, calls `+0x90`, then `FUN_143018030`. Slot values: `+0x20 = 0x14301a450`, `+0x28 = 0x143015840`, `+0x68 = 0x140360db0`, `+0x78 = 0x143016340`, `+0x80 = 0x143017510`, `+0x88 = 0x143016310`, `+0x98 = 0x143016c90`, `+0xa0 = 0x143019290`, `+0xc0 = 0x143017ba0`, `+0xc8 = 0x14035ea20`, `+0xd0 = 0x143017fc0`, `+0xd8 = 0x1430177c0`, `+0x108 = 0x14035f080`, `+0x138 = 0x14035d7e0`, `+0x140 = 0x143015860`, `+0x180 = 0x14035e3a0`, `+0x188 = 0x14035f1c0`, `+0x1d8 = 0x143018360`.

### Where isServer comes from

Chain, fully walked:

1. The obfuscated entry stub `FUN_147492bd0` builds a 5-field descriptor `{0x1403590c0, 0x140359050, 0x1403590b0, 0, "BattlefieldGame" at 0x14470e638}` (the `lea rax,[rip-0x7139b29]` at `0x147492be2` is the only reference to `0x1403590c0` in the image) and tail-calls `thunk_FUN_1507dbbb0`.
2. `FUN_1507dbbb0` calls `FUN_143018870(&block)`, directly or via `FUN_1413cd5a0` when `thunk_FUN_14b883890()` is true.
3. `FUN_143018870` injects `-loadPlatformGameCfg true`, allocates `DAT_1460b01d0`, reads `-startupDebugSpin` and spins on `DAT_14573f7c4`, reads `-server` (discarded), sets `DAT_14573f7c0 = FUN_1507e2300(...)`, and spawns the `"MainLoop"` thread running `FUN_14301a2f0` **only when that value is non-zero**.
4. `FUN_14301a2f0` calls `thunk_FUN_1507e2060(*param_1, *(param_1+0x20))` and then loops on `(**(code**)(*DAT_1460b01c8 + 0x20))()`.
5. `FUN_1507e2060` reads `-server` at `0x1507e208a` and **discards it** (`mov rax,[rbx]` at `0x1507e2096` overwrites the result), then `xor edx,edx` at `0x1507e2099`, `mov rcx,[rip-0xa731ed2]` (= `0x1460b01d0`, the allocator), `call rax` where `rax = 0x1403590c0`.
6. `0x1403590c0` is `movzx r8d,dl / mov rdx,rcx / xor ecx,ecx / jmp 0x14035a210`, so **isServer arrives in DL**.
7. `FUN_14035a210` does `movzx edi,r8b` at `0x14035a21f`, allocates 0x6f8 at `0x14035a232`, restores `r8b` from `dil` and calls the ctor thunk `0x143014b60` (a bare `jmp 0x1507cba10`) at `0x14035a24e`, then installs vtable `0x14470d800` and `mov byte [rbx+0x6f0],0`.
8. `FUN_1507cba10(this, ctx, isServerBool)`: `lea rax,[rip-0xb8fbd69]` (= `0x144ecfcc0`) at `0x1507cba22`, `mov [rcx],rax`, `mov [rbx+0x20],rdx`, **`mov byte [rbx+0x38],r8b` at `0x1507cba61`**, **`mov byte [rbx+0x39],0` at `0x1507cba65`**. Also `+0x18 = 8`, `+0x28` and `+0x30 = &DAT_1457a1880`, `+0x80 = 0`, `+0x88`/`+0x90 = this+0xa0`, `+0x98 = this+0x6a0` (the module vector), `+0x6d8 = 0`.

`FUN_143018870`'s own `call 0x143018500` path into `FUN_1507e2060` is **dead**: it is guarded by `DAT_14573f7c0 == 1`, and `FUN_1507e2300` returns only 0 or 2 (`puVar10` is set to `&DAT_00000002` only on the success path and stays 0 on the `0xb7` goto). The live path is the MainLoop thread body.

**A single-instance mutex, which matters for this project specifically.** `FUN_1507e2300` reads `-hideModalDialogs` (swapping `FUN_143019b90` for a no-op) and `-single` (discarded), then creates a named mutex `Global\{5C009BF0-B353-4fc3-A37D-...}` (string at `0x144ecfee8`). It returns 2 on success and **0 when `GetLastError()` is `0xb7` (ERROR_ALREADY_EXISTS)**, and a 0 means the process quietly shuts down and never builds the application. The guard is the mutex rather than `-single`. If a second copy ever fails to start silently, check this first.

### App class shape

Three vtables, dumped quadword by quadword:

- **Base `0x144ecfcc0`**, 60 slots (`0x000`..`0x1d8`, ending with `0x143018360`; the quadword at `0x144ecfea0` is ASCII `"loadPlatformGameCfg"`).
- **D1 `0x14470d618`**, 61 slots, ends at `+0x1e0 = 0x14035d8e0` because D2's table starts at `0x14470d800` = D1+0x1e8. Object size **0x6f0** (deleting dtor `0x14035a540` frees 0x6f0 at `0x14035a563`).
- **D2 `0x14470d800`**, 61 slots, ends at `+0x1e0 = 0x14035d8e0` because a fourth, unrelated vtable starts at `0x14470d9e8` (installed by `0x14035a580`, lea at `0x14035a58a`). Object size **0x6f8** (factory `0x14035a210`, dtor slot `0x10` = `0x14035a460` -> `jmp 0x147466240` frees 0x6f8).

A regex for `struct.pack('<QQ', 0x143018c80, 0x141392ca0)` returns exactly those three bases; a search for the qword `0x143016310` returns exactly `0x14470d6a0`, `0x14470d888`, `0x144ecfd48`, i.e. `+0x88` on each. **Slot `+0x88` is the `-dedicated` parser in all three, so patching that one function covers every instance and there is no fourth table to miss.**

Correction: "both derived vtables add slot `0x1e0` = the real createGame" holds for **D1 only**. D1 slot `+0x138` is `0x14035d8d0`, a two-instruction forwarder `mov rax,[rcx] / jmp [rax+0x1e0]` to `0x14035d8e0` (alloc 0x210). D2 slot `+0x138` is `0x14035d7e0` directly (alloc 0x240), and its inherited `+0x1e0` is never used by its createGame path. Since the factory installs D2, the process takes `0x14035d7e0`.

The createGame parameter block at `rsp+0x20` in `FUN_143017510`: `+0x00` = `*(void**)0x145bbb0e8`, `+0x08` = the app, `+0x10` = app+0x88 (the module vector), `+0x18` = `*(app+0x70)`, `+0x20` = SimulationTimeSettings `+0x38` ForceSimRate (from the global `0x14575a2d8`, record `0x145dadb90`), `+0x24` = the byte returned by app slot `+0x190`, `+0x25` = isServer, `+0x26` = isDedicated, `+0x28` = 0. Then `-editor` selects `[rax+0x140]` over `[rax+0x138]`, the result is stored at app+0x58, and the phase counter is set with `mov dword [rdi+0x6d4],7` at `0x1430176a4`. Correction: the editor branch receives the descriptor; `rcx = app` and `rdx = &block` are both set, and `0x143015860` is `mov rax,[rip+0x309a8e9]` (= the function-pointer global `0x1460b0150`), `mov rcx,rdx`, `jmp rax`, so it leaves the module entirely.

**The Game constructor ignores the dedicated byte.** `FUN_140359410(obj, params)` installs five pointers at `obj+0x00`..`0x20`, copies `params[0]`, `params[1]`, `params[2]` into `obj+0x28`/`0x30`/`0x38`, reads `*(u32*)(params+0x20)` twice (into `obj+0x138` and `obj+0x13c`), and writes the Game singleton `_DAT_14575a200 = obj`. It never touches `params+0x18`, `+0x24`, `+0x25` or `+0x26`. The following game init call `0x14035e600 -> 0x14747b3e0` consumes the same descriptor, including +0x25 to choose server/client init. The earlier claim that the flags die here was false.

**The module list.** `FUN_14035e3a0` (slot `+0x180`) reads `-editor` and, if set, tail-calls `FUN_14035cbf0(outVec, pair)`, an alternate list with37 factory calls. Otherwise it calls `FUN_14035ac10(outVec, pair)`. A linear capstone sweep of `0x14035ac10` to its `ret`/`int3` at `0x14035cbe2` gives 2682 instructions, **290 direct calls to 235 distinct targets**, of which 33 go to `0x14035a830`, literally `xor eax,eax; ret`. 200 of the 235 are one-instruction jmp thunks. Uniform shape: `mov rcx,rdi; call factory; test rax,rax; je skip; push`. A factory returning NULL omits its object from the vector but can still perform registration side effects. (An earlier count of 234 was not reproducible; 235 is the independently verified figure.)

**The ServerManager.** `FUN_142567e40`, base-class game slot 18. Only when its dedicated byte `this+0xcc` (from `arg+0x2e`) is set does it: (1) read `ServerSettings+0x11c` and set thread affinity; (2) run the platform assert; (3) call `FUN_14301c6b0(DAT_1460b0220)` and **`return param_1` if that returns 0**, skipping the DestructionManager allocation, `this+0x58` from `DAT_145f22058`, `FUN_1425fccb0`, the two `FUN_141392eb0` message-slot registrations (`0xc6e40ba0` and `0x6b6b3a22`), `-name`, the LevelSetup build, the `FUN_1425fa7e0` layer inclusion against GameSettings+0x90, `-saveGame`, and the tail call `FUN_142575c00` **that initializes listening through the selected transport**. The default transport is an in-memory queue, not an OS socket. A failure leaves the base object partial; the derived constructor continues dereferencing unset state, so “alive but deaf” was incorrect. `FUN_14301c6b0` is `if (!FUN_14301c570(this, DAT_1460aef30)) return 0; thunk_FUN_15080dcb0(this); return 1;`, and `FUN_14301c570` queues work via `FUN_142e7eec0` then spins `while (FUN_142e80b80(handle,5) == 0) { FUN_1413b3f20(&DAT_1447949d8); FUN_142e7f5a0(); }` before `FUN_142e7f540(handle)`.

---

## 8. Historical patch proposals (superseded; not validated recommendations)

### 1. Two-byte patch at `0x1507e2099`: make the App construct itself as a server

Bytes there are `31 D2` (`xor edx, edx`). Replace with `B2 01` (`mov dl, 1`), same length. DL flows through `0x1403590c0`'s `movzx r8d, dl` into `FUN_1507cba10`, which writes `app+0x38 = 1`. Leaving RDX's upper bits dirty is safe because of that `movzx`.

**Must land before `FUN_14301a2f0` (the MainLoop thread body) runs.** Patching later does nothing, because the byte is written exactly once at construction and nothing else ever writes it.

Expected effects, each with its address:
- `FUN_14035ec90` at `0x14035edfd` writes `GameRenderSettings.Enable = 0` **at settings-apply time**, before the traced normal device initialization and window request. Window creation still occurs; the early write changes initialization behavior and is not equivalent to a late poke. Other earlier graphics activity was not exhaustively excluded.
- The render module at game slot 12 (`0x14035efa0` / `0x14035f010`) is never allocated.
- `FUN_143017510` skips app slot `+0x28`.
- `FUN_14301a450` drives the game object directly and skips the frame-pacing sleep.
- `FUN_143016da0` mounts the server filesystem layout instead of the client one.
- `FUN_14035ec90` consumes `-serverInstancePath` into `ServerSettings+0x28`.
- `FUN_143018030` takes one fewer core.
- `FUN_14035f1c0` becomes eligible to return 1, which makes createGame run inline.
- The active D2 worker callback is14035f080->14bf04f80; the old1430176c0->1413b69d0 argument concerned a different inherited implementation. See the startup audit.

**UNTESTED live as a complete native-server boot.** The 2026-09-18 audit found the server-init stub; the effects above do not establish a running server. Window construction still follows the shared app path.

### 2. Force the DedicatedServer mode object

**Engine route, preferred.** Write 1 to `gameObject+0x238` and 1 to `gameObject+0x239`, then `calli 140360c90 <gameObject>`. `gameObject` is the qword at **`0x14575a200`**, and it must be the 0x240 derived class, so check that `*(void**)gameObject == 0x14470e220` first. With the name empty (it always is) and both override bytes nonzero, `bVar2` is true and the factory allocates 0xf0 and calls `FUN_142567d40`. The new object lands at `gameObject+0x78` with the old one released.

**Fully engine-native route.** Arm `+0x239` by making derived slot 18 (`FUN_14035d930`) run with `param_2[0x2e] == 0`, then publish message id `0xf5e71a27` on the bus at `*(0x145f22058)+0x18` with a payload whose byte at `+0xa2c0` is zero. The handler `FUN_1423a90f0` sets `+0x238` and re-selects the mode for you. The 2026-09-18 audit identifies the payload as a connection object and +0xa2c0 as a local-session hash-match result; see dedicated-trace-lifecycle.md.

**Fallback byte patch, untested, offered only as a last resort.** Replace the 5 bytes at `0x1423a54cc` with `E9 E1 01 00 00` (`jmp 0x1423a56b2`), sending every non-RenderFrames name down the Dedicated branch. Note this affects copy A only; copy B at `0x14035d5d0` is untouched.

**Hand-built object, least preferred.** Allocate 0xf0 and call `0x142567d40(obj, ctorArgs)` where `ctorArgs = {qword gameObject+0x48, dword ForceSimRate, byte 0, byte 0, byte 0}`.

Expected: `*(void**)modeObject == 0x144df7410`, `byte [modeObject+0x30] & 1` set, and the tick health message starts arriving every ten seconds.

### 3. Stop the render module without touching settings

Overwrite the qword at **`0x14470e280`** (derived game vtable slot 12) or **`0x14470da78`** (base) with a pointer to a `ret`. That is the single place the render module is allocated, and it runs once during game construction. Surgical, and it leaves the settings object untouched.

### 4. Inject a switch at runtime

`FUN_14091b4e0(argvBlock, name, valueOrNull)` where `argvBlock = thunk_FUN_148e796a0()` or directly `&DAT_1457a2260`. For `-dedicated` it must run **before app slot `+0x88`**, which Init calls second. Same mechanism the engine uses on itself for `loadPlatformGameCfg`.

### 5. Poke `GameRenderSettings.Enable = 0`

`*(u8*)(*(void**)0x14575a2d0 + 0x16c) = 0`, or `calli 1413915f0 <*0x145d65140> 145fed6c0` then `+0x16c`. **Known live result: 471 percent CPU to 235 percent, window and device still alive.** The mechanism is now explained: the render module is never rebuilt, but everything latched at init (the subsystem registered through app slot `+0x68` at `0x140360db0`) survives, and the window and device come from `FUN_142d3dfb0`, a different object on a different path. Item 1 is strictly better because the engine does this itself at the right time.

### 6. Hide the window

`obj = FUN_1413915f0(mgr, 0x14577f700)` (or read `0x145780700`), then write 1 to `obj+0x38` (Hidden) **before `FUN_1408061a0` runs**. Expected: no `ShowWindow`, no `SetFocus`, no monitor enumeration. **The window, the class registration, `UpdateWindow` and the 1000ms `SetTimer` all still happen.** This buys an invisible window, and nothing more.

### 7. Kill the swap chain

Set `NullDriverEnable` at **`+0xad`** on the RenderDevice object, reached as `FUN_1413914e0(*0x145d65140, 0x14481ba98)` or `DAT_146058d00[0x31e]`, before the swap-chain block at `0x142d4f449` runs. Expected: `createSwapChain` and `MakeWindowAssociation` are skipped entirely. **The D3D12 device is still created**, because `FUN_142d7d290` never consults `+0xad`.

Cheap adjunct: `CreateMinimalWindow` at `+0xa2` on the same object forces the back buffer to 16x16 at `0x142d4f3cb`.

### 8. Subscribe to the tick-health message

Register a subscriber for type id **`0x7c813e9e`** on the manager at `PTR_PTR_145d65148`. The dedicated mode hands you tick count, drift, catch-up time, resync accumulator, peak, window max, hitch count, mean and all eight frame-ratio buckets every 10 seconds, **with no hook and no patch**. The dispatcher `FUN_141392570` keys on `msg+0x08` and gates on `msg+0x10 == 0xff` as a wildcard. Prefer this over polling.

### 9. Read the mode object's counters live

Given the mode object at `gameObject+0x78`: tick count `+0x3c`, hitch count `+0x40`, sim time `+0x50`, last real time `+0x58`, window peak `+0x70`, window max `+0xb0`, histogram `+0xc8`..`+0xe4`. All plain reads, no hook.

### 10. Two live tick knobs on the mode object

- **`+0x44`** raises the threshold at which the catch-up sleep engages (it is `ms * 0.001` seconds). Read every tick, so a poke takes effect immediately and nothing overwrites it. Cheap trade of tick precision against CPU.
- **Bit 1 of `+0x30`** is the only bit `Update` reads (`(*(uint*)(param_1+0x30) >> 1 & 1)`). Setting it makes sync mode 0 cap to the target rate instead of free-running.
- **`in+0x10`** on the tick input is an unconditional per-tick sleep the mode honours regardless of sync mode, if you drive the tick yourself. Useful for throttling an idle server without touching any setting.

### 11. Make createGame run inline

With `app+0x38` already set, clear **`ServerSettings+0x136`** (`obj = FUN_1413915f0(mgr, 0x145f432c0)` or read `0x14575a2e0`). `FUN_14035f1c0` then returns 1 and Init calls app slot `+0x80` inline on the calling thread instead of submitting `"initJob"` to the job system.

### 12. Hook the platform, with a caution

`calli 141388d70 1` calls the engine's own setter and rewrites both name globals consistently. **Read both getters first so you can put the values back.** `FUN_141388d50()` and `FUN_141388d60()` take no arguments.

**Caution: seven consumers put the PascalCase name straight into asset paths.** Set the platform to 1 and the process starts looking for `Output/DedicatedServer/`, `/LCU/x_DedicatedServer`, `/native_data/Data/DedicatedServer/loc/` and a DedicatedServer-flavoured superbundle root, none of which ship in a retail install. And the only behavioural branch it unlocks (`0x14256803a`) merely skips registering two audio resource type ids into a write-only set. **The upside is silencing one telemetry record. It is a telemetry lever rather than a rendering one.**

A cleaner alternative that works whatever the timing: hook `FUN_141388d50` and `FUN_141388d60`, which together intercept **every** platform-name consumer in the process.

Byte-patch alternative: `0x143016330` holds `31 C9` (`xor ecx, ecx`); `B1 01` (`mov cl, 1`) is the same two bytes and makes the tail jump call the setter with 1. Prefer the `calli`.

### 13. Handles for a DLL

- **Game object**: the qword at `0x14575a200`, written at `0x1403596ef`, one code reference.
- **App object**: `0x1460b01c8` is dereferenced by the main loop in `FUN_14301a2f0` as `(**(code**)(*DAT_1460b01c8 + 0x20))()`, so it holds the app pointer. **UNVERIFIED reference count.** `0x1460b01d8` is write-only (two writes: `0x143014e96` in the dtor, `0x143015970` in Init), and `0x1460b01d0` is the allocator. If `0x1460b01c8` disappoints, the fallback is hooking one of `FUN_143015940` (`0x143015940`), app slot `+0x80` (`0x143017510`) or app slot `+0xc8` region (`0x14035ec90`), all of which receive the app in RCX.
- **Settings manager**: the value at `0x145d65140`; getter `FUN_1413915f0(manager, record)`; by-name getter `FUN_1413914e0(manager, nameString)`.
- **Command line**: `FUN_1413aa1d0(char* name, char* default, int* cursor)` is a plain three-argument call you can invoke live to ask what any switch resolved to.
- **RTTI is unusable.** The quadword at vtable-8 is either a code pointer or ASCII in every case tried, and where it is a plausible pointer the type-descriptor RVA at `+0xc` is `0xcccccccc` or similar. An offline COL resolver over ten vtables (`0x144ecfcc0`, `0x14470d618`, `0x14470d800`, `0x14470d9e8`, `0x1449330c8`, `0x144773c68`, `0x144df4428`, `0x144eeacf8`, `0x144eecc30`, `0x144df7410`) resolved no type name.
- **Nearby strings are not class names.** `"RuntimeMain"` at `0x144ecfca0` and `"GameMain"` at `0x14470d5c0` exist but have zero code references (RuntimeMain's only hit, `0x144418cb4`-style, is data inside the string blob). They are neighbours of the vtables, which counts as coincidence rather than evidence.

### 14. Things that do nothing, recorded so nobody retries them

- `GameRenderSettings.NullRendererEnable` (+0x171). No reader anywhere. Two independent scans.
- `NetworkCoreSettings` +0x2c, +0x30, +0x34, +0x3c. No reader.
- `ServerGameSettings` +0x7d. No reader.
- `-server`, `-single`, `-platform` on the command line. All three results are discarded (`0x1507e208a`, `0x14301895e`, `0x1507e24e0`, `0x14035edc0`).
- `-startWithScreenRenderDisabled` on a DX12 run. Its only writer lives in DX11-only code that the DX12 path never enters.
- `-noBorder`, `-noResize`, `-noTaskbar`, `-alwaysOnTop`. Win32 style bits only; no combination prevents `CreateWindowExW`.
- `-editor` on a server is not a demonstrated server solution. It selects a real alternate37-call module list, contrary to the former zero-module claim.
- Poking `app+0x39` after startup. Both readers run once during Init.
- Searching for a headless/nowindow/norender/nogpu switch or string. There is none, in ASCII or UTF-16.
- Searching for a stored platform enum integer. There is none; every consumer re-derives it by parsing a name.
- The DirtySDK role enum value 2 at `ctx+8` `+0x534`. Different namespace entirely.
- Chasing `DedicatedServerCpu` as a headless lever. It pins one thread once.

---

## 9. What is still unknown, and the next concrete step for each

**1. Does the `0x1507e2099` patch actually boot?**
Nobody has run it. It is the single highest-leverage change in this document and it is entirely untested.
*Next step:* patch the two bytes in a copy of the binary (or write them from a DLL that loads before the MainLoop thread starts), launch, and check three things: `app+0x38` reads 1, `GameRenderSettings.Enable` (`*(0x14575a2d0)+0x16c`) reads 0, and the process reaches the main loop rather than exiting at the mutex.

**2. Which global holds the app object?**
`0x1460b01c8` is dereferenced by `FUN_14301a2f0`'s loop, which makes it the app pointer, but no reference count was run on it and one angle asserted no readable app global exists (based on `0x1460b01d8`, which really is write-only).
*Next step:* one live `read 1460b01c8 8` while the game is running, then read `+0x00` of the target and compare to `0x14470d800`.

**3. The override message payload.**
`FUN_1423a90f0` checks `dword [rdx+0xc] == 0xf5e71a27` and `byte [*(rdx+0x30) + 0xa2c0] == 0`. Neither the payload class nor the meaning of `+0xa2c0` is known.
*Next step:* start from the publisher at `0x14eaf3a70`-`0x14eaf3a90`, which sets `msg+0x30` and calls `FUN_141390940`, and identify what object it puts there. Then read `+0xa2c0` of that object live.

**4. Is `0x144df7410` really 2 slots?**
The string boundary (`"HasLoadSession"` before, and `FUN_142569580` installing `0x144df7420` as a different 0x200-byte class's primary vtable) is strong, and it contradicts two earlier readings of 36 and 78 slots.
*Next step:* run `get_bulk_xrefs` on `0x144df7418` through `0x144df7440` at 8-byte stride. If every interior slot past `+0x08` has zero xrefs and every slot from `0x144df7420` traces to `FUN_142569580`'s class, it is settled.

**5. What is the subsystem behind app slot `+0x68`?**
`FUN_140360db0` allocates 0x218 with vtable `0x144713d38` and appends it to App+0x90, gated on the latched Enable. Calling it "render-subsystem bring-up" is UNPROVEN; the vtable has no reflection string above it.
*Next step:* dump `0x144713d38` slot by slot and decompile slot 0 and the tick slot, or look for a reflection string within 0x40 bytes before the table.

**6. `GameSettings+0x18`.**
The rewrite in `FUN_14035ea20` (1 or 2 -> 1; 0, 8 or 10 -> 0) is a fact; calling it a platform enum is a guess contradicted by the `FUN_14b73d6b0` numbering. It is not a reflected field.
*Next step:* trace `FUN_14139e220` (which produces the client-branch value) and the `"PlatformMode"` telemetry key `FUN_14035ea20` logs immediately after.

**7. The `0x144665xxx` IAT slot identities.**
Every Win32 API name in section 7 is an inference from argument shape. The import table is stripped and the slots point outside the dump.
*Next step:* one live `read` of each slot while the game is up, then match the returned addresses against the exports of the loaded modules. Do the whole table in a single batched `repl.send`.

**8. `FUN_14301c6b0(DAT_1460b0220)`.**
This is the gate that can leave a dedicated ServerManager half-built with no listen socket. Nobody has watched it return.
*Next step:* if a dedicated attempt produces a server with no socket, set a `hwbp` on `0x142568073` and read AL. Do not blame the listen code.

**9. The `+0x9f` gate at `0x142d746c0`.**
The holder is `*(DAT_146058f98 + 0x22f0)`, a different object from the display manager's `this[0x31e]`. The link to `ScreenRenderEnable` rests on the offset alone.
*Next step:* read both pointers live and compare; if they differ, dump 0x160 bytes of the second object and look for a reflection record pointer.

**10. `EntitySettings+0x40 == 12`.**
The one live consequence of `-dedicated` beyond the module list is gated on that equality at `0x14d800920`, and the call it then makes (`0x1422b5320`) was never chased.
*Next step:* read `EntitySettings` (record `0x145e9a680`) `+0x40` live. If it is 12, decompile `0x1422b5320`.

**11. What the retail process actually does at `FUN_1430176c0`'s two guards.**
Setting `app+0x38` only reaches the thread-pool platform if the config string at `settings+0x20` is non-empty and app slot `+0x188` returns false.
*Next step:* live-read `settings+0x20` and call slot `+0x188` before assuming the byte took effect.

**12. Whether `FUN_142e800f0`'s platform-prefixed fallback matters.**
The lowercase platform name feeds an asset lookup key `<platform>/<name>` at three sites. It is inert while the platform is 0, and it is one more reason flipping the platform is risky.
*Next step:* only if item 12 of section 8 is ever attempted, instrument `FUN_142e800f0` for lookup failures.