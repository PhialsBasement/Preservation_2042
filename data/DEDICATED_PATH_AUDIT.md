# Retail dedicated/server path versus game/client path

2026-09-18. Four parallel analysis tracks: application startup, module
registration, rendering/UI dependencies, and server lifecycle. This report
supersedes conflicting conclusions in [the older notes](DEDICATED_MODE.md).
Analysis targets: Ghidra `bf2042_live_image.bin` and the unpacked PE
`BF2042_unwrapped.exe`. The installed game executable is renamed
`EAAntiCheat.GameServiceLauncher.exe`; it is the game for this investigation.
All addresses are VAs at preferred image base `0x140000000`; subtracting the
base gives an RVA, not necessarily a file offset. Map through PE sections
when reading the file.

## Main result

**The retail native server startup reaches a stub where server initialization
should happen.** Both base and derived game vtables have server-init
slot+0x40 = `0x14035ef90`, bytes `32 c0 c3` (`xor al,al; ret`). The common
initializer ignores that false result. The subsequent server tick returns
early if `game+0x108` has no ServerManager. Thus setting `isServer` is not
evidence of a functioning dedicated server, even if the process stays alive.

Substantial server code survives: context and manager creation, level-load
transitions, simulation updates, network connection handling, and a
`DedicatedServer` pacing object. The verified creator route belongs to
the client/listen-server lifecycle. Reusing these pieces to replace the
missing native initialization remains an implementation task, not something
the render-disable experiment accomplished.

## The startup fork

```mermaid
flowchart TD
    A[Retail entry: isServer hardcoded false] --> B[Construct application]
    B --> C[Settings and filesystem setup]
    C --> D[Window creation: shared path]
    D --> E[Build modules using isServer and isDedicated]
    E --> F[Construct game and run common initialization]
    F --> G{createGame descriptor isServer}
    G -->|false| H[Client init: module hooks, client, mode, sim thread]
    G -->|true| I[Server init slot: return false stub]
    H --> J[Client state machine can invoke server creator]
    J --> K[Server context, manager, level loading, mode selection]
    I --> L[App server ticks: return early without manager]
```

The native server branch has meaningful differences *before* the stub:

| Decision | Normal client | Native isServer path |
| --- | --- | --- |
| Settings | Normal game settings initialization | Clears GameRenderSettings.Enable at14035edfd; consumes serverInstancePath |
| Filesystem | User profile/local app data, screenshots, temp/crash directories | Server common/instance mounts; instance logs/temp/crash paths |
| Window | Win32RenderWindow -> CreateWindowExW | Same window construction chain remains reachable |
| Module registration | Client variants and client-only registrations | Server audio/graphics variants; several omitted modules and registrations |
| Chunk preload | SpChunks and MpChunks | Same common preload |
| UI preload | App+0x28 loads UI | App+0x28 skipped |
| Game render object | Constructed when Enable=true | Suppressed by Enable=false |
| DX12 device path | Client graphics callback requires Enable=true | Server graphics callback is a no-op; client init also skipped |
| Game bootstrap | Client object, module+a0/+a8, mode selection, simulation thread | Server-init stub; those client bootstrap operations are skipped |
| Frame dispatch | Client pacing and simulation integration | Direct server tick; null-manager guard prevents simulation after the stub |

The actual fork is `0x14747b491`: createGame descriptor+0x25 selects game
vslot+0x40 versus+0x48. The descriptor bytes do **not** die at the game
constructor; the following init call consumes them.

## Four meanings that must stay separate

| Name | Location | Established meaning |
| --- | --- | --- |
| App isServer | app+0x38 | Chooses startup, filesystem, module, bootstrap and tick branches; retail entry supplies0 |
| App isDedicated | app+0x39, command line `-dedicated` | Distinct settings/module flag; does not set isServer |
| Manager dedicated flag | spawn descriptor+0x2e -> ServerManager+0xcc | Enables affinity/platform/asset-load prerequisites and manager-specific behavior |
| DedicatedServer mode | game+0x78, vtable144df7410 | Clock/sleep/catch-up/statistics implementation; creates no server or level |

The normal spawn-descriptor producer `0x14259a5d0` leaves+0x2e zero.
There is no demonstrated automatic copy from app.isDedicated into that byte.
The current shim's `hostlocal dedicated` writes+0x2e, while `MkJob`'s
`dedicated` option writes+0x32, a different field. This audit records that
discrepancy without changing either command.

The mode delegate's connection payload+0xa2c0 is a local-session hash match.
Its zero case can trigger Dedicated pacing on an existing listen server.
The interpretation as a different-session/remote-connection transition is
a strong inference from the producer chain. It is not a headless boot signal.

## What the render-disable experiment established

The reverted experiment used the engine's early Enable=0 store while
retaining the client bootstrap. Previous live reads confirmed Enable=0,
renderer singleton145f53c90=null, and a later access violation at141d1c3e0.
This audit did not rerun that experiment.

The fault is now identified precisely:

```text
DiceUIFlowStateListenerEntity callback +0x88 (141d14f70)
  -> registration (141d281b0), using singleton145e3bbc0
  -> hash lookup (141d1c3c0) on FlowManager+0x68
  ->141d1c3e0 reads [RCX+0x10]
  -> missing FlowManager gives RCX=0x68 and read address0x78
```

FlowManager is created by BFUISystem after UI bundle loading and a resource
lookup succeed. It is not constructed directly by the game-render object.
Relevant client UI module callbacks continue registering UI factories, but
the derived client checks its render-capability predicate before invoking
them. Early Enable=0 sets client+0x98 and suppresses BFUISystem construction;
the manager consequently never exists. This later trace is detailed in
[`headless-ui-lifecycle.md`](headless-ui-lifecycle.md).

**Early and late render disabling are not lifecycle-equivalent.** The early
write can prevent object/device initialization; the existing delayed write
does not undo construction that already happened. Both leave client
startup decisions in place unless other flags/paths change. Neither is
equivalent to the native server branch.

A visible HWND is compatible with disabled rendering: window creation is
independent of the device and game-render-object gates in this build.

The subsequent opt-in candidate combines early Enable=0, the existing
no-local-client connection patches, and the native shared-surface window.
Live boots have no visible game window, null renderer/device globals, and
a loaded startup-level server. The remaining login stall is separate:
native online services exist and are being updated, but the custom server
bootstrap waits for the player auth-code callback. Current live login
state and the native owner chain are recorded in
[`headless-login-live-trace.md`](headless-login-live-trace.md); this is not
yet a completed live multiplayer-hosting validation.

## Surviving server creation and its prerequisites

The verified path is client state ->14259a5d0 ->client+0xe8 creator interface
->1403618c0 (game+8 secondary interface). It creates server context, calls
module hooks, constructs the manager, stores game+0x108, and reevaluates
the mode. Level-load initiation and local connection are later transitions.

The derived manager chain allocates0x188 and reaches the base142567e40
through14912a850 and14e1ea2c0. For manager dedicated=true, the base requires
an asset-load/WorldListReport gate14301c6b0. This is not established as an
online-auth gate. If it fails, the base returns partially initialized;
derived code continues using null state. That is more serious than the old
description of an otherwise healthy server that cannot listen.

The fallback transport is an in-memory packet queue: its bind method copies
an address, and send/receive use a locked global port-indexed queue. The
actual game module can replace it through hook+0x1d8, reaching140b82990.
That selector chooses memory transport for spawn+0x31 or+0x2c, or a matching
level/gamemode configuration; otherwise it builds the alternative transport
14b699290. Its default socket chain reaches platform socket construction with
arguments `(2,2,0x11)`, consistent with IPv4 datagram/UDP, then the bind path.
Import identity is inferred from call shape; no external connection was
validated. Thus real socket machinery survives, but a generic successful
listen result still does not establish which transport was selected.

The suspected bootstrap callback in1425fffc0 was also resolved: its target
15080f690 appends a callback to a vector. That call does not itself create a
server. Invocation of registered callbacks remains a wider analysis boundary.

## Coverage, remaining questions, and next implementation boundary

The audit follows application construction through settings, window creation,
module selection, game init dispatch, first server tick, the client-driven
server creator, manager prerequisites, and mode selection. It examines all
235 unique factory bodies across 290 calls, plus selected lifecycle callbacks.
Critical vtable targets, stub bytes and misleading decompiler results were
cross-checked against PE instructions. Static xrefs were supplemented by
raw pointer and instruction scans where Ghidra omitted references.

It does **not** prove every possible indirect callback in this image has
been exhausted, nor demonstrate a successfully booted native dedicated
server. Remaining concrete boundaries are:

1. Resolve any common startup callback that could supply the missing server
   bootstrap despite the explicit stub.
2. Verify the selected transport and its socket/bind results at runtime;
   the static module selector is traced, but external reachability is not.
3. Reconstruct the missing server-init sequence: correct spawn descriptor,
   server context and resources, manager, level start, mode and tick state.
4. Identify the first missing BFUISystem lifecycle transition if continuing
   with a client-bootstrap/no-render design.

These are different from patching the render byte. No game source, installed
DLL, configuration, or running process was changed by this audit. The
earlier experiment remains reverted. Only research artifacts were added or
corrected; two missing Ghidra function definitions were added as analysis
metadata by the lifecycle track.

## Detailed evidence

- [Startup, flags, filesystem, window and device](dedicated-trace-startup.md)
- [Module and resource-registration differences](dedicated-trace-modules.md)
- [Rendering and exact DiceUI failure chain](dedicated-trace-render.md)
- [Server lifecycle, descriptors, transport and pacing](dedicated-trace-lifecycle.md)
- [all 235 factory decompilations and call-site inventory](dedicated-module-factory-audit.json)
