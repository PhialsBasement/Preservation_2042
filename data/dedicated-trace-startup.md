# Dedicated path audit: application startup, filesystem, window, graphics device

Audited 2026-09-18. Read-only reverse engineering; no patches, launches, restarts, or changes to the analysis database. This report covers the retail application path in the image used by the renamed `EAAntiCheat.GameServiceLauncher.exe`, not an independently obtained dedicated-server executable.

Evidence: Ghidra `bf2042_live_image.bin` decompilation, dumped reflection records read from that program, and independent Capstone disassembly/vtable reads from `BF2042_unwrapped.exe`. Addresses are preferred-image VAs, base `0x140000000`; obtain RVAs by subtracting the base. **RVA is not generally a PE file offset**: the offline reads here use `pefile.get_data(rva, size)`. Ghidra has missing functions and incorrect inferred prototypes in several important places. The disassembly resolves those cases below.

## Findings

1. The native application server flag changes much more than rendering: settings, writable mounts, UI preload, module class selection, worker setup, and subsequent game initialization. Merely reproducing its `Enable = 0` store does not reproduce those other branches.
2. **This retail application's native server branch still constructs a Win32RenderWindow and requests an HWND.** The entire chain from application initialization to the OS message handler is established below. The window is independent of the device and the small game render-module object.
3. The normal graphics-device startup has two relevant gates: a server-specific module vtable makes the graphics initialization callback a no-op; in the client vtable, the same callback only constructs the renderer when the latched `GameRenderSettings.Enable` byte is nonzero.
4. `app+0x38`, `app+0x39`, the platform name, the window, the graphics-device object, and the pacing mode are distinct mechanisms. There is no evidence that toggling one substitutes for all the others.

## 1. Application construction and flag sources

`0x1507e2060` reads the `server` command-line token but does not use the return value. At `0x1507e2099`, `xor edx, edx` supplies false to the application factory callback. The chain is:

```
1507e2060: factory(allocator, false)
  -> 1403590c0: movzx r8d,dl; mov rdx,rcx; xor ecx,ecx
  -> 14035a210: allocate 0x6f8; constructor; install vtable 14470d800
  -> 143014b60 -> 1507cba10
       1507cba61: mov byte [rbx+38],r8b
       1507cba65: mov byte [rbx+39],0
```

`app+0x38` is therefore the construction-time server flag. Separately, application slot `+0x88`, `0x143016310`, reads `-dedicated` and writes its presence to `app+0x39` at `0x143016332`. The same function unconditionally supplies `ECX = 0` to `0x141388d70 -> 0x14b73d6b0`, selecting Win32 platform names, even if either application flag is nonzero.

The actual derived application Init slot `+0x18` is **`0x14035e430`**, not `0x143015940`. Its wrapper registers a callback, calls base Init `0x143015940`, then performs additional telemetry/callback setup and writes `app+0x6f0 = 1`. Base Init itself is `void`; failure of an internal prerequisite returns early rather than returning a boolean to that wrapper. A late wrapper-side flag alone is therefore not proof that game initialization succeeded.

## 2. Actual boot order and failure gates

The following table uses the actual application vtable `0x14470d800`. Calls are in `0x143015940` unless specified. Several functions return true unconditionally, but the caller still contains the listed failure checks.

| Call site | App slot / function | Meaning established by this audit |
|---|---|---|
| `1430159ce` | `+1d8 = 143018360` | Supplies a byte to an external context's `+d0` callback. |
| `1430159e2` | `+88 = 143016310` | `-dedicated` and Win32 platform-name setup. |
| `1430159ee` | `+78 = 143016340` | Branch/database configuration. |
| `143015a4f` | `+98 = 143016c90` | Filesystem setup, mounts `/data`; failure exits at `143015a57`. |
| `143015a63` | `+a0 = 143019290` | `xor edx,edx; jmp 143019970 -> 1507e60b0`; initfs mount/load through `142ecc570`; failure exits at `143015a6b`. |
| `143015a77` | `+c0 = 143017ba0` | Lua configuration: package path `/data/Scripts/Packages/?.lua`, command-line settings input, `Scripts/Game/Startup.lua`. |
| `143015a8d` | `+110 = 14035d920 -> 143015870` | Asset/resource setup through `1501f1000`, stored at app+68. |
| `143015aa7` | `+b0 = 14035ef20 -> 147482e20` | Telemetry, including server flag via `143016530`. |
| `143015acf` | `+d0 = 143017fc0 -> 1507d9b00` | SharedTypeDescriptors and Patch EBX loading. |
| `143015b03` | `+c8 = 14035ea20 -> 14035ec90` | Settings setup including native `Enable=0`; failure exits at `143015b0b`. |
| `143015b57` | `+d8 = 1430177c0 -> 1507d2450` | Unconditional Win32RenderWindow request; failure exits at `143015b5f`. |
| `143015b6b` | `+e0 = 14301aa30` | Waits for a first window handle, up to roughly 3001 iterations of 5 ms while window system is alive. No app-server gate. |
| `143015b94` | `+a8 = 143016da0` | Server/client writable filesystem fork. |
| `143015ba0`, `143015bac` | `+b8`, `+f8 = 140359060` | No-op callbacks. |
| `143015bb8` | `+100 = 14035f0c0 -> 143017b90 -> 150270040` | Once-only localized resource setup via `142e87400`. |
| `143015bf8` | `+180 = 14035e3a0` | Module factories receive `{app+38, app+39}` loaded at `143015be5/bed`. See module audit for ordinary/editor lists. |
| `143015c3c` | `+68 = 140360db0` | Additional application module setup; receives same flag pair. |
| `143015c4c` | `+90 = 1430179c0 -> 1507d2e80` | Registers init callbacks on context interfaces and waits for completion. |
| `143015c5f` | `143018030` | User.cfg / worker limits / application `+108` worker implementation. |
| `143015c6a`, `143015c76` | `+120`, `+118 = 143017aa0 -> 1507d8b90` | The latter allocates app+70 and invokes every module `+20` with rendering byte and branch/database fields. |
| `143015ca5` | `+188 = 14035f1c0` | Selects inline game creation or `initJob`. |
| `143015cba` or `initJob` | `+80 = 143017510` | Creates game and calls game Init with the same descriptor. |

At `143015adb` there is another virtual `+c8` call, but its receiver is an external context, **not the application**. Do not count it as another execution of the application's native renderer-disable routine.

### Settings branch

`14035ec90` first calls `143015df0`; that base routine calls application `+e8 = 1430194c0` to load settings assets. Raw assembly of `1430194c0` shows asynchronous resource request `142e7eec0`, pumping/waiting with `142e80b80(handle,5)`, and failure returns; it does not itself branch on application server flags. Its successful boolean is returned through the base routine.

The derived function then reads `-platform` and discards it. It branches on `app+38` at `14035edcc/14035edd0`:

- Client: assign `GameSettings+18 = 14139e220(0)`.
- Server: resolve GameRenderSettings record `145fed6c0`, execute `14035edfd: mov byte [rax+16c],0`, and copy `-serverInstancePath` to `ServerSettings+28` if supplied.

The surrounding `14035ea20` has another server branch at `14035ea38`: GameSettings+18 values 0/8/10 become 0, 1/2 become 1, and other values remain unchanged. Naming the enum's semantic values requires separate evidence; the numeric mapping is established.

## 3. Window creation is independent and unconditional here

This closes a gap in the older notes, which discussed Win32Window's internals without establishing its boot caller.

1. `1507d2450` invokes app `+190` at `1507d24b8`. In the derived application this is `14035f150 -> 147487540`, a getter for GameRenderSettings.Enable. **The return value is discarded**: the next instructions load the name-buffer pointer and zero ECX. There is no branch or store of AL.
2. At `1507d25dd`, it supplies reflection hash **`0x7d082ca6`** to `142be6fd0`; at `1507d25f2` it calls `140806120 -> 1489a68a0` with the returned type and window parameters.
3. The live-image reflection metadata at **`146949dc0`** has this hash, object size `0x1a0`, and constructor pointer **`142e40d20` at record+50**. `142c01d60` allocates the reflected size and dispatches that constructor. `142e40d20` installs **Win32RenderWindow vtable `144eb3168`**.
4. `1489a68a0` calls newly created window object's `+48`, which is `140806840`. This copies title/size/position and other fields, zeros its HWND, and posts message **`0x8007`** with the window pointer. Assembly: `140806939: mov edx,8007`; `140806954` tail-jumps through IAT slot `144665cb8`.
5. The main OS-thread pump `140806a80`, entered from `143018870`, checks **MSG.hwnd == 0**, then `message == 0x8007` at `140806af3`, and invokes the window object's `+20` at `140806b01`.
6. In Win32RenderWindow, `+20 = 1408061a0`, the Win32 window creation routine. Its `CreateWindowExW`-shaped imported call is at `1408064e6`, followed by the HWND store. The import identity is based on arguments and existing IAT analysis; this audit did not resolve the live operating-system import by symbol.

The type hash in step 2 is a literal. No server flag chooses a different type. The caller's parameter construction zeros the flags at the end of the window descriptor. Its call to the Enable getter does not select a null/shared-surface class.

**Consequences:** an HWND appearing is expected on this retail native-server branch and does not show whether graphics-device or game-renderer initialization ran. Conversely, skipping graphics-device initialization does not guarantee windowless startup. The request occurs before module-list construction, so omitting a later client-only module cannot cancel this earlier HWND request.

The older description of the message case as `lParam == 0` is incorrect: Ghidra's `lStack_68` is the first field of MSG, i.e. **hwnd**, while the `wParam` field supplies the object pointer.

## 4. Graphics-device initialization: closed normal startup chain

This is a separate object chain from both the HWND and the small game render module allocated by game slot `+60`.

### Module-vtable gate

Factory chain **`1434ddf60 -> 1434dded0 -> 151516cd0`** reads the application flag pair:

| Factory input | Vtable | Module `+a0` callback |
|---|---|---|
| `pair[0] == 0`, client | `144f25c88` | `1435353d0 -> 1515aef50` |
| `pair[0] != 0`, server | `144f25e48` | `140359060`, no-op |

Both factories also register a renderer-factory pointer through `14301b880`. A later derived registration may replace that pointer; the base and derived constructors below converge.

Game client initialization **`14035e720`** reads `GameRenderSettings.Enable` once at `14035e7a2`, then passes the address of that local byte to every module's `+a0`. The client module callback's Ghidra function is missing, but its complete raw body begins `1515aef50` and ends `1515af0c6`. The common initializer is `14747b3e0`; as established by the lifecycle audit, its server branch skips this client initializer entirely and instead invokes the server-init stub. The alternate module vtable remains a separate gate if analyzing reuse of the client initialization sequence.

At `1515af097`, `movzx r8d,byte [rbx]` takes that local Enable byte. The call at `1515af0ad` enters **`14301b370`**. That function always runs `143069e90`, then **`14301b3a0: test bl,bl; 14301b3a2: je 14301b3c1`** skips the renderer factory when Enable is zero. Thus the client callback still has earlier registration work, but no renderer construction through this branch with Enable clear.

### Renderer and D3D12 chain when the gate passes

```
14301b370, indirect factory call 14301b3ad through global14573f808
  -> 1434a30b0                            [base factory]
     or 1425f4d80 -> 14ebd8140             [derived factory]
  -> 14374aa70                            [both allocate/construct size0x24d70]
       call14374ae00 -> 142cd09e0 -> 14fe02c60
  -> 142cc7b90                            [size0x1580 renderer core]
       if device global14604d4b8 is null:
         if !Render.ForceDx11(+165):
           call142cc860c -> 142d7dd40 -> 150032c60
             loads d3d12.dll; allocates0x7ee0
             -> 142d6ca40                  [DX12 object ctor, vt144ea3378]
             -> 142da0720                  [device capability probe]
               -> 142d7d290               [D3D12CreateDevice paths]
               -> checks capabilities and releases probe device
         if ForceDx11:
           call142cc863a -> 142d4d390 -> 142d3dfb0
       call142cc864f -> device vtable+28
         DX12 vtable144ea3378+28 = 142d8a990
           -> 142d7d290 again, then queues/fences/resources/etc.
```

The backend decision is **ForceDx11**, not GameRenderSettings.Enable. Enable has already gated construction higher up. A failing DX12 factory with ForceDx11 false does **not** visibly fall back to DX11 in this code: the DX11 branch at `142cc8627` still requires ForceDx11. The unconditional device-vtable call that follows requires a non-null backend.

`142d8a990` checks display-setting `+ad` (NullDriverEnable) near its start, but merely clears another display flag (`+a5`) before unconditionally calling `142d7d290`. This independently confirms that this null-driver setting does not mean “never create D3D12 device.”

**Scope of proof:** the normal module-driven graphics-device creation path is downstream of settings initialization and its native Enable write. This audit has not exhaustively excluded every graphics API call or transient adapter probe elsewhere in all initializers. Replace “before any device exists” with the precise sequence above. No actual GPU-less server boot was tested.

## 5. Filesystem and asset differences

The writable-mount fork is application slot **`+a8`**, not a “config vtable slot +4”. In `143016da0`, `143016dd6` tests `app+38` and `143016dda` jumps to the client branch when zero.

| Client | Server |
|---|---|
| `/user_profile` from override or user-profile base + branch/app name | `/server/common` from `1413aa1c0 -> 14333b140` |
| `/user_localappdata` | `/server/instance` from app `+1d0` override, else profile base + app/branch name + `\\Server` |
| `<profile>\\Screenshots` mounted as `/screenshots` | `<instance>\\Logs` created |
| `%TEMP%` + app name, or `<profile>\\Temp`, mounted as `/temp` | Instance directory itself mounted as `/temp` |
| `<profile>\\CrashDumps` mounted as `/crash_dumps` | Instance directory itself mounted as `/crash_dumps` |

`app+1d0 = 14035e3f0` returns `ServerSettings+28`; the earlier `-serverInstancePath` copy therefore connects directly to the server filesystem override. Both paths finish by configuring crash-dump output to `/crash_dumps`.

This fork happens after `/data`, initfs, SharedTypeDescriptors, settings loading, and the window request. It changes writable locations; it is not proof of a server-only asset universe.

Later, `143017510` always calls app `+30 = 1430199f0`, which requests **SpChunks and MpChunks**. Its branch at `143017584/588` skips app `+28 = 143015840` for server apps. That skipped routine requests **`UI`**, literal at `14480c0c8`, through `142e80270`. This is a concrete asset-load difference that an Enable-only patch leaves unchanged.

## 6. Worker scheduling and descriptor propagation

`143018030` loads `/native_data/User.cfg` and applies `maxProcessorCount`, `minProcessorCount`, `minFreeProcessorCount`, `minUnusedProcessorCount`. At `1430182a9/2ad` it tests `app+38`; if true, it decrements the max-processor field at config+28. This is a numeric limit adjustment, not proof that actual total live OS thread count decreases by exactly one.

The actual D2 application's `+108` callback is **`14035f080`**, which reads app+38 at `14035f090`, calls app+188 at `14035f094`, and dispatches to `1415d2a50 -> 14bf04f80(config, inlineInit, isServer)`:

- With inlineInit false, allocate/configure a 0x80 worker object, storing `(isServer != 0)` at object+18, publish through `145def808`, then `1415d2880` applies the configuration.
- With inlineInit true, use the `1413b0ef0` branch instead.

The older notes' `1430176c0 -> 1413b69d0` thread-profile path is a **different, inherited application implementation**, not the actual D2 `+108` callback. Its existence cannot establish the active retail server worker behavior.

`14035f1c0`, app+188, returns true only when `app+38 != 0` and `ServerSettings+136 == 0`; the relevant branch is `14035f1c8` and second check `14035f1ff`. Base Init then calls `+80` inline at `143015cba`; otherwise it builds `initJob`, whose callback `143014860` invokes the same app slot. “All game work is on MainLoop” overstates the thread model: the process main thread pumps OS messages, MainLoop runs application initialization/ticking, and game initialization may run as a job.

`143017510` invokes module callbacks in order `+30`, app+30 and optional app+28, module+70, constructs the game, module+78, and **game+08 Init** at `14301767f`. The descriptor includes `+24 = Enable`, `+25 = app+38`, `+26 = app+39`, and remains live through both game construction **and Init**. See the lifecycle report for the verified server/client branches inside game Init. A constructor not reading the bytes does not make them dead.

## 7. Platform names are still Win32

Independently verified `143016310 -> 14b73d6b0(0)` sets two string globals: PascalCase `145591010 = Win32`, lowercase `145591018 = win32`. The setter writes strings, not a global integer enum. Application server mode does not automatically switch these names to DedicatedServer.

`142ecc570`, reached by initfs loading, uses the PascalCase platform in `/LCU/<name>_<platform>` and native patch/filesystem names. Consequently a speculative platform change also changes asset paths very early, before the server writable-mount fork. The current evidence supports keeping these mechanisms distinct; it does not establish that a retail installation contains all DedicatedServer-named asset variants.

## Corrections to the older reference

- Native application server mode in this retail path still requests an HWND, proved end-to-end here.
- The window constructor is not `142d3dfb0`; that is the DX11 backend path. The application requests the reflected Win32RenderWindow separately.
- The device is initialized through a module callback guarded both by server/client module selection and Enable, not by the presence/absence of the small game render-module allocation alone.
- `14035e720`'s Enable-gated virtual `+68` receiver is the **game**, whose slot is `140361090`. It is not application `+68 = 140360db0`; those callbacks have different responsibilities.
- “Flags die in the Game constructor” is incorrect for the complete call chain: the descriptor goes on to game Init.
- The D2 worker callback is `14035f080`, not inherited `1430176c0`.
- Init slot+18 is the derived wrapper `14035e430`; filesystem fork is app slot+a8.
- The window-thread special message checks MSG.hwnd, not lParam.
- The older claims that an early Enable change is “strictly better,” that one flag suffices for functional headless hosting, and that the native write proves no prior graphics activity are not warranted.

## Remaining limits

The ordinary startup chain, HWND creation, device creation gates, writable-mount branch, UI bundle preload branch, and active worker setup are established statically. Successful server startup still depends on the alternate module implementations and game lifecycle/resource paths traced in the companion reports. This report does not establish successful network listening, compatibility of every retail asset with server-only modules, or safe behavior of all unload/shutdown paths. No binary changes are proposed as a proven complete dedicated-server solution.

## Follow-up: headless client-host path and exact UI suppression

Follow-up tracing after the user authorized work toward a headless version of the existing host path closes the Enable-to-UI dependency. These are additional static findings, not a successful launch result.

### The platform-interface read is the missing link

`145729c30` is published at `14fd7424c` by the function beginning `14fd74030`. Its primary vtable is `144e83060`. Slot `+20` is `142c8b730 -> 14fd88a30`, whose body explicitly resolves GameRenderSettings (`145fed6c0`) and copies:

```
output+00 = settings.Enable (+16c), instruction14fd88a4c
output+04 = settings+118
output+08 = settings+d4
```

The client constructor `14258ab50` calls that platform-interface slot, then sets **client+98 = !output[0]**. The rendering/UI agent traced the client's vtable+e0 (`142596420 -> 14e9b8be0`) to return false when client+98 is set; otherwise it rejects EntitySettings.ExecutionMode==1. Client initialization `140a49e20` consults this predicate twice. The second call at `140a49edd`, branch at `140a49ee5`, controls invocation of the BFUISystem factory callback at client+598/invoker+5b0.

Therefore early Enable=0 **does directly suppress BFUISystem construction**, via a latched client field; restoring the skipped game-render-init virtual call cannot fix that. The platform getter reads Enable directly, whereas `14e9e9090` is unrelated sublevel-context setup and discards the apparent extra Enable argument.

### Always-run graphics support already has a null implementation

`14301b370` always calls `143069e90`, with Enable still in R8B; the inferred Ghidra caller prototype omits that third parameter. `143069e90` does different work for that byte:

- Enable=true: allocate a 0x4f0 Schematics implementation, primary vtable `144ed2070`, register it through the supplied manager.
- Enable=false: allocate an 8-byte null implementation at `1460b0bd0`, vtable `144ed1c68`, with mostly no-op methods and a zero-return method.

This does not require forcing renderer construction back on. The higher-level small render-module call `140361090` simply null-checks `145f53c90` and dispatches its vtable+0; it cannot independently create the UI manager when that object is absent.

### Scope of a possible UI-only recovery

The BFUISystem constructor `140de4040`, its bases `141d02c40 -> 142ef4c00`, and initial virtual `+38 = 140ded8a0 -> 149e9fd90` were inspected. These bodies allocate CPU helpers/collections, register message handlers, and initialize UI-resource/settings helpers. No direct device construction or unguarded device-global dereference appears in these inspected bodies. The missing function at `149e9fd90` was created in Ghidra only after verifying the incoming thunk and actual prologue, under the user's later authorization to create missing analysis functions.

However the **full** callback `140e1efb0` also constructs UI rendering adapters, including `142f33180` and `142f42170`, and later UI update/resource realization has not been established GPU-independent. Forcing the second creation branch is therefore a candidate requiring further lifecycle validation, not a complete proven patch. Forcing the shared client+e0 predicate globally would also enable its other callers and the first platform/account-init branch in `140a49e20`; that is broader than restoring one missing UI dependency.

For a server that does not need frontend UI, preventing the frontend entity graph from loading is a separate strategy under investigation by the lifecycle/root tracks. An absent UI manager is only consistent if the content/lifecycle path also avoids entities requiring that manager.

## Follow-up: making the shared-surface window choice complete

The existing `use_server_window(0)` class-hash patch alone is incomplete for this main-window call site. The reflected SharedSurface class is present: type record `14667f720` has hash `c3a9f85f`, allocation size `188`, constructor `140806cd0`, and vtable `144773870`. Its constructor installs that vtable and zeros `+180`; its common base constructor remains obfuscated in this dump.

`1489a68a0`, called from main-window initialization, invokes only the new object's vslot `+48`. SharedSurface's slot is `140806960`: it copies the same descriptor fields as `140806840`, ending at byte `+179`, and zeros `+150`, then returns. It does **not** post the `8007` create request. The main app discards the returned object; the later wait `14301aa30` only polls the window registry. Thus the old class-hash-only change has no demonstrated route to execute the synthetic create virtual, and can leave the registry empty until the roughly 15-second wait expires.

A coherent import-time selection consists of the class-hash change **and** changing SharedSurface's `+48` slot at `1447738b8` from `140806960` to `140806840`. Raw assembly confirms both functions copy identical fields through `+179` and zero `+150`; the latter then gets the engine OS thread id and posts `8007` with the object in wParam. It does not write the RenderWindow subclass fields at `+188` or above. This preserves SharedSurface's own constructor and its create virtual. No RenderWindow constructor flag clearing or fallback vtable substitution is needed for this selection.

The resulting existing thread path is:

1. `140806840` posts `8007` at `140806939`/`140806954`.
2. `140806a80` sees thread message `8007` and invokes the object's `+20` at `140806b01`.
3. SharedSurface `+20 = 140806170` sets `obj+179 = 1`, stores synthetic counter `145515a88` into `obj+150`, increments the counter, and calls `140807050(obj,true)`. There is no CreateWindowEx call in this create body.
4. `140807050` registers key `obj+150` and value `obj` using `140804fe0`; the map node has key `+20`, value `+28`. It skips the first-window OS operation when `obj+179` is set. The registry count lives at `145515a40`.
5. First-window getter `1489a7c00` returns the **window object pointer** from the first map node's `+28`, not an HWND. Consequently a registered SharedSurface object satisfies `14301aa30` without an OS window.

This is static evidence for the synthetic create/registry/wait sequence, not proof that all later game code tolerates a synthetic handle. Early `GameRenderSettings.Enable=0` separately suppresses graphics device and BFUI construction; the headless runtime still needs validation. A patch installed from DllMain must only change validated bytes/pointers; it should not call engine constructors or initialize the window system under the loader lock.

Additional bounded checks: the common base constructor `140804ee0 -> 1488f07d0` is shared with normal Win32Window constructor `140804e20 -> 1488efc30`; its body is obfuscated, so a full no-CreateWindow proof for that base was not obtained. Exact initializer/create disassembly and map evidence are saved in [dedicated-window-evidence.md](dedicated-window-evidence.md).

Synthetic-handle consumers are not universally protected by `+179`: modal helper `143019b90` does check `+179 == 0` before its HWND operations, but input-related `14271d0b0` and `142712610` extract `firstWindow+150` for OS calls without that check; their reachability with Enable zero remains unresolved. Screenshot helper `140a8bc10` also treats a nonzero handle as usable. Outer loop `14301a2f0` sends messages `800a` and `800c` to that handle. These observations limit the static guarantee to window initialization/registration, and should not be represented as proof that all input and shutdown behavior works with the synthetic window.
