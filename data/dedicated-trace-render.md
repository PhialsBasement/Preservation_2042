# Dedicated-path audit: rendering and DiceUI failure

Date: 2026-09-18. Read-only static audit of `bf2042_live_image.bin` in Ghidra and `BF2042_unwrapped.exe`; no runtime writes, launches or patches. Addresses are absolute VAs at image base `0x140000000`. The installed target is the game renamed `EAAntiCheat.GameServiceLauncher.exe`.

Follow-up: [headless-ui-lifecycle.md](headless-ui-lifecycle.md) closes the callback/Enable dependency and identifies the actual realm filter. Early Enable=0 latches `client+0x98`, which suppresses BFUISystem construction. The `creationDescriptor+0x121` comparison below is an unidentified boolean filter, not a proven realm check.

## Findings that change the interpretation of the experiment

The observed access violation was a **DiceUI flow-state listener registering with an absent `DiceUI.FlowManager`**. The manager is created through the BFUISystem lifecycle, not directly by the game-render-module constructor. Early `GameRenderSettings.Enable = 0` suppresses both the game-render object and a separate device-init path while client initialization continues. A null renderer global alone therefore does not establish the exact causal mechanism that left the UI manager absent.

The native server branch avoids the client-init routine entirely, but in this executable the server-init virtual slot is a `return false` stub. Avoiding the UI crash this way would not prove successful server initialization. See `dedicated-trace-lifecycle.md` / parent integration for the complete game branch audit.

## Crash identity and exact null chain

Prior live observations supplied to this audit: `GameRenderSettings.Enable == 0`, game-render global `0x145f53c90 == 0`, repeated fault at `0x141d1c3e0`, read address `0x78`, `RCX = 0x68`, and missing manager `*(0x145e3bbc0) == 0`. This pass independently verified the code explaining those observations; it did not re-run the failing launch.

| Item | Address / evidence |
|---|---|
| Native entity vtable | `0x14492cb60`, slot `+0x88 = 0x141d14f70` |
| Native entity getType | `0x141d14f60`: `lea rax,[0x145e3b7e0]; ret` |
| Native type record | `0x145e3b7e0` -> header `0x146820480`; header hash `0x816735a3`, object size `0xa0` |
| Named reflected wrapper | Record `0x145e3b7c0` -> header `0x14681ff50` |
| Wrapper name evidence | Static initializer `0x14021b280` passes literal `0x14492cd60`, `DiceUIFlowStateListenerEntity`, to `0x142bf2b40`; at `0x14021b2d8` / `0x14021b2df` sets the wrapper's parent/native-type record to `0x145e3b7e0` |
| Manager singleton | `0x145e3bbc0` |
| Manager ctor | `0x141d1b710`, allocation size `0x98`, vtable `0x14492d810` |
| Manager identity evidence | Vtable `+0x08 = 0x141d2c400`, which returns `0x14492d890`, literal `DiceUI.FlowManager::create`; companion slots return `::preUpdate`, `::update`, `::postUpdate` |

Thus the entity's native implementation has a stripped/hashed type header, but the named wrapper directly identifies it as **DiceUIFlowStateListenerEntity**. It should not be called an unidentified graphics resource.

`0x141d14f70(entity)` snapshots `DAT_145e3bbc0` without a null check, resolves data/property/event bindings, then calls:

```c
FUN_141d281b0(flowManager, entity + 0x38, *(entity + 0x30) + 0x20);
```

`0x141d281b0` first checks the two ID words at its third argument `+8` and `+0xc`. If both are nonzero, it calls `0x141d1c3c0(flowManager + 0x68, &ids)`. That function accesses the hash-table bucket count at `this + 0x10`:

```asm
141d1c3e0  mov r10d, dword ptr [rcx + 0x10]
```

A zero FlowManager therefore gives `RCX = 0x68`, then a read at `0x78`, exactly matching the reported fault. This is a manager-lifetime / entity-activation dependency, not a fault in a D3D call.

## FlowManager producer and teardown

The singleton has ten Ghidra references: eight reads and two writes. The writes are:

- `0x141d1b710`: publishes the allocated manager to `DAT_145e3bbc0`, installs vtable `0x14492d810`, initializes collections at `+0x18`, `+0x38`, and `+0x68`.
- `0x141d1cb50`: deleting destructor clears the singleton after destroying those collections; frees `0x98` when requested.

The construction chain is:

```text
BFUISystem lifecycle
  -> 0x140debb30(BFUISystem)
       requires BFUISystem+0xba0 != 0
       if BFUISystem+0x810 == 0:
         settings record 0x145ca5ab0 -> cached 0x145c57f00
         0x142e800f0(1, settings+0x38, record 0x145c9c8e0, 0)
         stores result at BFUISystem+0x810
         if nonnull -> 0x141d0be30(BFUISystem, resource)
            alloc 0x88 -> 0x141cec730; add to BFUISystem+0x798
            alloc 0x98 -> 0x141d1b710; add to BFUISystem+0x798
            alloc 0x38 -> 0x141d328d0; add to BFUISystem+0x798
            create further UI managers / UI state
```

`0x140debb30` has real direct calls at `0x140df36e6` and `0x140df4832`, despite Ghidra reporting no references. The latter is inside BFUISystem virtual method `0x140df46e0`, vtable `0x14480c3d0 + 0xb0`.

`BFUISystem+0xba0` is **not** simply another name for Render.Enable. Constructor `0x140de4040` clears it at `0x140de4231`. State-transition handler `0x149e7cf20` initiates a load from settings `+0x60` through `0x142e7eec0`, polls its handle with `0x142e803f0`, and stores `AL` from completion `0x142e7f540` into `+0xba0` at `0x149e7d00a`. Manager construction waits for that load and for the `settings+0x38` resource lookup to succeed.

BFUISystem construction itself is `0x140e1efb0`, allocating `0xdd0` and calling `0x140de4040`, which installs `0x14480c3d0`. String references in state handling explicitly say `BFUISystem`.

## UI module and render-enable mismatch

Module factory `0x140dca390` forwards the module descriptor's isServer byte to `0x149f60b30`. It always returns a `0x30`-byte module with vtable `0x144810588`. Some type registration calls inside this factory occur only when isServer is false, but the module is not entirely removed on the server branch.

Its relevant lifecycle slots:

| Slot | Implementation | Observed behavior |
|---|---|---|
| `+0xa0` | `0x140e27e20` | Creates module helpers and registers more UI functionality; does not inspect the passed Enable byte |
| `+0xa8` | `0x140e28130` -> `0x149f6cae0` | Gets client singleton via `0x142594200`; if present, installs callbacks into `client+0x578` and `client+0x598`; does not inspect the passed Enable byte |
| `+0xc0` | `0x140e28390` | Teardown includes additional calls gated on the passed Enable byte |

The `+0xa8` callback registration at `0x149f6cbc7` takes the address of `0x140e1efb0`; the destination callback storage is `client+0x598` at `0x149f6cbf5`. Registration survives early render-disable. The follow-up trace establishes that client initializer `0x140a49e20` conditionally invokes it, and the latched inverse Enable at `client+0x98` suppresses invocation when Enable=0. BFUISystem is then absent, rather than stalled during bundle initialization.

## Entity factory has a separate boolean gate

Factory object `0x145e3b890`, vtable `0x14492ce28`, is initialized by `0x14021c5d0` with data record `0x145e3e090`.

Its creation entry `0x141d16310` jumps to `0x14c878dc0`:

1. Fetch `*(creationDescriptor+0x110)` and invoke its virtual `+0x10`.
2. Compare returned AL with `creationDescriptor+0x121` at `0x14c878dd7`.
3. Mismatch returns null; match allocates `0xa0` and installs entity vtable `0x14492cb60` at `0x14c878e37` / `0x14c878e3e`.
4. Registers native type `0x145e3b7e0` through `0x1422b67b0` at `0x14c878efb` onward.

The `+0x110` object is EntityData, whose `+0x10` method returns false for this type. The meaning of `+0x121` remains unidentified; this is **not proven to be a realm comparison**. The gate does not check the game-render singleton or Render.Enable. The follow-up report separately proves that data vslot `+0x20` returns `Realm_Client=0`, with actual realm filtering in generic entity creation `0x1422ce720`.

A nearby nominal registration function, `0x141d1cc20`, is `lea rcx,[0x145e3b890]; jmp 0x140359060` where the destination is a no-op. Do not infer useful registration work merely from its name or proximity.

## Renderer module is a separate lifecycle

Game render-module allocation is `0x14035efa0` (derived, `0xb0` bytes) / `0x14035f010` (base, `0xa0` bytes), controlled by settings record `0x145fed6c0`, cached `0x14575a2d0`, byte `+0x16c`. The global is `0x145f53c90`.

Derived constructor `0x1490efac0` calls base `0x14e8804c0`, installs derived vtable `0x1447a8080`, secondary vtable `0x1447a80f0`, and bytes `+0xa8/+0xa9 = 1/0`. Base constructor installs `0x144df49a8`, creates helpers at `+0x18/+0x20`, and initializes three collections. **Neither constructor creates the DiceUI FlowManager.** Base deleting destructor `0x142555b60` destroys helpers and collections, then frees `0xa0` if requested.

Client game init `0x14035e720` latches Enable, broadcasts it to module `+0xa0` callbacks, constructs the client simulation, conditionally invokes **game** `+0x68`, then broadcasts module `+0xa8` and starts GameSimulationLoop. Game `+0x68 = 0x140361090` forwards into the render-module vtable `+0`, if its global is nonnull. It is **not** app `+0x68 = 0x140360db0`; the previous DEDICATED_MODE notes conflated these distinct objects/vtables.

Derived render init is `0x140a616f0 -> 0x149111b50 -> 0x142558e50`. The latter uses default callback `0x142556590` when null. This builds a render-mode helper; it is not the FlowManager constructor chain above.

## Window and graphics device: independent gates

The startup agent independently traced these during the same audit (see its report for full instruction-level evidence):

- Window construction occurs before module lifecycle through app slot `+0xd8`, even with isServer or Enable changed. The result is a Win32RenderWindow and `CreateWindowExW` still runs.
- Graphics module factory `0x1434dded0 -> 0x151516cd0` selects client vtable `0x144f25c88` or server vtable `0x144f25e48` using the descriptor isServer byte.
- Client module `+0xa0 = 0x1435353d0 -> 0x1515aef50` passes Enable into `0x14301b370`; conditional `0x14301b3a2` skips render-device construction when false. The server module's same slot is no-op `0x140359060`.
- Enabled DX12 chain reaches `0x142d7d290` (D3D12 device creation) through `0x142d6ca40 -> 0x142da0720`.

Therefore a visible window is compatible with both game-render-module and device suppression. It is not an adequate success/failure indicator.

## What must match before another experiment

1. Entity activation and its UI manager lifetime must agree: either initialize FlowManager before a valid DiceUIFlowStateListenerEntity registers, or avoid activating the client UI entity graph through the correct realm/content/lifecycle path.
2. App isServer, module factory descriptor, resource/entity realms, filesystem/content layout, game init dispatch, and simulation mode are separate decisions. A Render.Enable write changes only part of that set.
3. Switching to the server-init slot in this client build is not a substitute for implementing the missing server lifecycle: the slot is stubbed. Its lack of a UI crash would be a weaker result than a running server.
4. Patching a null check at the observed fault would conceal one failed dependency. It would not validate UI initialization, rendering teardown, resource loading, or server operation.

The follow-up report resolves the callback consumer, first omitted BFUISystem lifecycle step, and actual realm values/filter. The exact startup resource graph and every possible UI activation route remain unverified. This original audit alone did not justify a patch; the follow-up evaluates avoiding local client replication through the existing hosting path.

## Reproduction notes

Ghidra HTTP endpoints used: `decompile_function`, `get_function_by_address`, `get_xrefs_to`, `read_memory`, targeted to `program=bf2042_live_image.bin` at localhost:8089. Missing function definitions and xrefs were checked against offline PE bytes with Capstone and RIP-relative/qword reference scans. In particular, no-xrefs results for `0x140debb30`, `0x140e1efb0`, and several thunk destinations are incomplete; raw PE scans recovered real references. Ghidra also mislabels the allocator/free helper as noreturn in several decompilations, so truncated cleanup paths should not be treated as proof of control-flow termination.
