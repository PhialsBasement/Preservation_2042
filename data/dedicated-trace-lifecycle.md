# Dedicated versus client lifecycle: independently checked trace

Date: 2026-09-18. Scope: static analysis of the open Ghidra program
`bf2042_live_image.bin`, cross-checked against `BF2042_unwrapped.exe` using
PE mapping and Capstone. Addresses below are VAs at image base `0x140000000`.
No game code, installed DLL, or live process was changed. Two missing Ghidra
function definitions were created for analysis; this changes analysis metadata
only. The definition at `0x1425ce624` is an unwind fragment, so its decompiled
incoming variables must not be treated as a valid standalone function signature.

## Main finding

The actual retail game object's native server initialization slot is a
three-byte false-return stub. Setting the app's `isServer` byte does route to
that slot, but does not construct a server manager or a pacing mode there.
The same retail image contains substantial working listen-server machinery,
server simulation, network connection handling, and a mode named
`DedicatedServer`. Those surviving pieces do not establish a complete native
dedicated startup sequence.

## 1. Three distinct descriptors/flags must not be conflated

| Object/descriptor | Fields | Verified consumer |
| --- | --- | --- |
| App | `+0x38 isServer`, `+0x39 isDedicated` | App createGame `0x143017510` |
| createGame descriptor | `+0x24` app option; `+0x25 isServer`; `+0x26 isDedicated` | Game init `0x14747b3e0` |
| Client-constructor descriptor | `+0x00` simulation rate; `+0x08 game+8` creator interface; module lists at `+0x10/+0x18` | Client ctor `0x14258ab50` |
| Server-spawn descriptor | `+0x2c`, `+0x2d`, `+0x2e dedicated`, `+0x30`, `+0x31`, `+0x32` are distinct bytes | Creator `0x1403618c0`, manager ctor `0x142567e40` |
| ServerManager | `+0xcb = spawn+0x2c`; `+0xcc = spawn+0x2e`; `+0xe0 = spawn+0x32` | Constructor and subsequent manager behavior |

`0x143017510` calls the game constructor and then game vtable `+0x08` with
the **same createGame descriptor**. The constructor `0x140359410` indeed does
not consume its flag bytes, but the following init method does. The old claim
that these flags "die" at the constructor is false.

The normal client spawn producer `0x14259a5d0` constructs a different block
at `rsp+0x30`. Its initial vector zero stores cover spawn `+0x2e`. It then fills
`+0x2c`, `+0x2d`, `+0x30`, `+0x31`, and `+0x32`, **leaving `+0x2e` zero**.
Thus there is no demonstrated automatic forwarding of app `isDedicated` to
ServerManager `+0xcc` on this path.

The shim's existing `hostlocal dedicated` patch at RVA `0x259a75d` explicitly
writes spawn `+0x2e` (`rsp+0x5e`). By contrast, `MkJob` in
`dll/runtime/local_server.inc` writes its `dedicated` option to spawn `+0x32`.
Those commands do not currently set the same flag. This audit leaves them
unchanged.

## 2. The actual startup branch, including the stub

App `0x143017510` creates the derived 0x240-byte game via `0x14035d7e0`.
Its primary vtable is `0x14470e220`; the base game's is `0x14470da18`.
Both point slot `+0x08` at `0x14035e600`, a thunk to `0x14747b3e0`.

The critical instructions are:

```asm
14747b491  cmp byte ptr [rdi+25h],0 ; createGame.isServer
14747b495  mov rdx,rdi             ; same createGame descriptor
14747b498  mov rax,[rbx]            ; game vtable
14747b49b  mov rcx,rbx
14747b49e  je 14747b4a5
14747b4a0  call qword ptr [rax+40h] ; native server init
14747b4a3  jmp 14747b4a8
14747b4a5  call qword ptr [rax+48h] ; client init
14747b4a8  mov rcx,[rbx+80h]        ; optional sim thread resume
...
14747b4c3  mov al,1                ; ignores branch result!
```

| Slot | Derived game | Base game |
| --- | --- | --- |
| `+0x40` server init | `0x14035ef90` | `0x14035ef90` |
| `+0x48` client init | `0x14035e6e0` -> `0x14035e720` | `0x14035e720` |

`0x14035ef90` is byte-for-byte **`32 c0 c3` = `xor al,al; ret`**,
followed by `int3` padding. This is independently checked from the PE and
Ghidra. It is a shared false-return function, so its many unrelated references
do not imply another server implementation.

Before the fork, common init performs:

1. `0x14035f100`, an unconditional true-return check.
2. Game slot `+0x60`: derived `0x14035efa0`, which constructs the render module
   only if `GameRenderSettings.Enable` is true.
3. `0x1425fffc0`: settings/startpoint work, `isDedicated`-gated settings-global
   update, stores the module list at `0x145700628` and isServer at
   `0x145700630`, and calls a global callback.
4. `0x1425764c0` -> `0x14e929850`: shared/static server-related setup.
5. `0x142576400` -> `0x14e927d20`: three registry initialization calls;
   this thunk does not consume the apparent dedicated parameter.

None of the visible bodies above calls the server-manager construction slot.
The module-list callback was subsequently resolved as listener registration
(section 10); later module callback phases remain a separate boundary.

## 3. What client initialization actually builds

`0x14035e720` does the following, in order:

1. Initializes client engine context (`0x145f31400`) and latches Enable.
2. Calls each module's `+0xa0` with the latched render flag.
3. Registers client message listeners and initializes shared client state.
4. Constructs the client via game slot `+0x80`, storing it at `game+0xf0`.
   Derived constructor chain is `0x14035d330` -> `0x1490a5c50` ->
   `0x14e015500` -> `0x14258ab50`. The final constructor publishes
   the client global `0x145f3e4d8` and stores `game+8` as `client+0xe8`.
5. Registers `game+0x10` with the client via `0x142598c10`.
6. If Enable, calls **GAME** slot `+0x68 = 0x140361090`.
7. Calls module `+0xa8` hooks, publishes a message, selects mode through
   game slot `+0x38 = 0x140360c90`.
8. Creates `GameSimulationLoop`, entry `0x1403590a0` -> `0x140359f80`,
   and stores its thread object at `game+0x80`.

**Correction to old notes:** game slot `+0x68` is not app slot `+0x68`.
`0x140361090` loads global `0x145f53c90`, tests it, and tail-calls that render
module's first virtual method with the client context and `r8d=0`.
The app slot's `0x140360db0` allocating a 0x218 module is a different path.

## 4. What the first native server tick can do after the stub

Game ctor `0x140359410` zeroes mode `+0x78`, simulation thread `+0x80`,
client `+0xf0`, and manager `+0x108`; it sets game state `+0x140` to 1.

App tick `0x14301a450` retains common app jobs, module updates, asset-manager
pumping and command processing. Its branch at `0x14301a70a` selects native
server game slot `+0x20` and skips the client deadline/wait block.
Game slot `+0x20 = 0x140361e20` immediately checks:

```asm
140361e26  mov eax,[rcx+140h]
140361e2f  test eax,eax
140361e31  je 140361e8b
140361e33  cmp qword ptr [rcx+108h],0
140361e3b  je 140361e8b
```

With no manager, this method returns without selecting a mode, pacing,
creating a manager, or doing server simulation. The preceding game slot
`+0x18 = 0x140361f90` also gates its work on `game+0xf0`, which remains null.

If an external callback supplies a manager, slot `+0x20` then calls
`0x140361d80` (build pacing input and invoke `mode->Update`) followed by game
slot `+0xc8 = 0x140361ea0`. That runs message dispatch, server update
`+0xe8 = 0x1403620c0`, and module tick `+0xf8 = 0x140362020`.
`0x140361d80` dereferences the mode pointer without a null fallback: creating
a manager without arranging mode selection is also insufficient.

**Bounded conclusion:** the visible native server init/tick sequence has no
self-start transition after the stub. Common app callbacks can still run; an
untraced module callback could perform additional work. This is not a proof
that no hidden implementation exists anywhere in the image.

## 5. The surviving creator and listen-server route

`0x1403618c0` is secondary-interface slot 0 at **game+8**, not the game's
primary slot 0. Its only raw pointer occurrences in the entire PE are
`0x14470db48` and `0x14470e350`, the two creator vtables. An executable-section
E8/E9 target scan found no direct calls/jumps to it. The vtables are installed
by the base/derived game constructors.

The independently verified indirect caller is `0x14259a7ec` in
`0x14259a5d0`: `client+0xe8 -> vtable[0]`, using the creator pointer described
above. The enclosing client state method `0x14e9cecb0` returns state 5 while
blocked, otherwise invokes `0x14259a5d0` and returns 6. An executable-wide
search of the common `mov rcx,[reg+0xe8] ... call [rax]` encoding found this
one creator use among four unrelated/destructor candidates. This scan does
not cover arbitrary register aliases or every possible indirect-call encoding.

Creator `0x1403618c0`:

1. Creates server context through `0x14e9039d0`, publishing `0x145f22058`.
2. Calls module `+0x100` hooks and allocates the 0x3980 server-side helper.
3. Populates spawn descriptor allocator, rate, module lists and interface data.
4. Calls game slot `+0xa8` for the server game context, then `+0x90` for manager.
5. Stores manager at creator `+0x100` = **game+0x108**.
6. Calls manager slot `+0x10`, allocates game+0x100 timing state, invokes
   render/module server hooks and module `+0x1e8` hooks.
7. Sets game `+0x145 = (spawn+0x2c || spawn+0x2d)` and reevaluates game mode.

Derived game slot `+0x90 = 0x14035d930` both arms the mode delegate and
constructs a manager. Its full ctor chain is:

```text
14035d930 alloc0x188
  ->14912a850
    ->14e1ea2c0
      ->142567e40 (base ServerManager)
```

The old table describing the derived slot only as "arms the override" omitted
its manager construction. The base game uses `0x14035da10`, alloc0x160,
directly calling `0x142567e40`.

The client route also explicitly starts loading through creator slot `+0x70`
if `client+0xb8` is null, and then connects the local client. Building a manager,
starting its level load, connecting a client, and running its ticks are separate
transitions. Existing shim `hostlocal`/`noconnect` patches work on these client
transitions; they do not demonstrate a native dedicated boot.

## 6. Dedicated manager preconditions and failure behavior

Manager ctor `0x142567e40` stores `spawn+0x2e` at `this+0xcc`, also seeding
`+0xe3/+0xe4/+0xe5`. Only for that byte does it perform thread-affinity handling,
check platform enum 1, and call `0x14301c6b0` at `0x14256806e`.
`test al,al` at `0x142568073`, then `je 0x14256843d`, skips the rest on failure.

This gate is an **asset-load/world-list gate**, not established online auth:

```text
14301c6b0
  ->14301c570(ctx, global1460aef30)
    ->142e7eec0 submit load
    ->142e80b80(handle,5), loop pumping142e7f5a0
    ->142e7f540(handle) returns success to caller
  ->15080dcb0 loads "WorldListReport" through142e800f0
    -> resolves its entries with142e801c0
```

Ghidra marks `0x14301c570` void, but its assembly epilogue preserves the
return from `0x142e7f540`; the boolean caller is real.

On success, the manager connects to the server context, registers message
slots, constructs destruction/level state, applies layer inclusion, reads
`-saveGame`, and initializes its network side via `0x142575c00`.

**Failure correction:** the base ctor returns its partially initialized object,
but the actual derived chain `0x14e1ea2c0` / `0x14912a850` does not propagate a
failure status. It continues using manager `+0x58` (left null by the base early
return), including writes through `[manager+0x58]+0xc8`. A dedicated failure
is not safely characterized as just an "alive but deaf" server; a later null
access is statically implied on this derived chain.

## 7. "Listen succeeded" does not guarantee an OS network socket

`0x142575c00` creates a server network object through the injected factory at
manager `+0x140` (default `0x14256ba80` -> `0x1425c7950`, alloc0x4700).
It parses `-listen host:port[-lastPort]`, obtains the settings fallback port,
and retries `0x142a2d010` over the configured range. Success publishes the
network object at server-context `+0xb0`, attaches the simulation clock, enables
network state, and emits a server-started message.

The transport argument comes from an explicit ctor argument, otherwise module
hook output `+0x08`, otherwise a default:

```text
14b698650 -> transport vtable1448a9370
transport+0x10 =141371f80
  parse address through141372590
  allocate socket14b697760, vtable1448a92a0
  socket+0x98 =141371f20
```

`0x141371f20` only copies the sockaddr and extracts the port, then returns
true. The corresponding send `0x141372f40` copies packets into a global
port-indexed queue (`0x145d5b630`); receive `0x141372ad0` reads that queue under
`0x145d5b600`'s lock. This is verified in-memory transport behavior, not an OS
bind. Section 9 resolves the module-supplied transport selector and its alternate
OS socket path; actual runtime selection remains unverified.

## 8. Dedicated mode is a pacing object, and can be used by a listen server

The two mode factories and selection logic in the older notes are substantially
correct. Derived factory `0x1423a5440` builds `0x142567d40` (0xf0 bytes,
vtable `0x144df7410`) when the mode name is Dedicated, or an empty name and
either no client (`game+0xf0 == 0`) or the armed delegate's two bytes are set.
Raw direct-call references to its ctor are only `0x14035d69a` and
`0x1423a56cc`, the two factories; no raw pointer occurrence was found.

Normal client init creates `game+0xf0` before selecting a mode, producing the
Default/Sleeping class initially. Native server init never invokes selection:
the fact that a hypothetical request with no client would select Dedicated
does not mean that request actually occurs after the stub.

The derived manager setup calls `0x1423a9140`, setting
`game+0x239 = (spawn+0x2e == 0)` and subscribing delegate `game+0x220` to the
server bus. Its handler `0x1423a90f0` reacts to message ID `0xf5e71a27` only
when the payload object's `+0xa2c0` is zero, sets `game+0x238`, and invokes mode
selection if armed.

The payload is now partly identified: `0x14eaf3810` publishes **its own
connection object** as message+0x30 after network connection initialization
`0x142a2ce10`. That object's ctor `0x1425c7070` installs vtable `0x144dfff28`,
stores its parent server network object at `+0xa238`, and initializes
`+0xa2c0=0`. A second writer at `0x1425cea5f` sets `+0xa2c0` according to:

```text
bswap(djb2_xor(localSessionIdString, initial=0x1505)) == received32BitValue
```

The string source is `0x1413aa3e0` -> `0x143a8c9b0`, whose fallback parses
`sessionId` or generates a session identity. The received value is read as
four bytes during connection setup. Thus `+0xa2c0` is a same-session identity
test. **Strong inference:** the delegate moves a listen-server simulation to
Dedicated pacing when a different-session/remote connection initializes.
This is not evidence of a separate headless server process.

`DedicatedServer` Update `0x1425766d0` performs clock reads/sleeps, catch-up,
statistics, and reporting through `0x142578310`; it neither creates managers
nor loads levels. Game tick input `0x14035e210` chooses sync mode and optional
loading sleep. With no client and a loading/absent manager it selects sync0
and `DedicatedServerSleepInMsDuringLoading * 1,000,000` ns. With a running
server it normally selects sync2. The independent simulation thread loop
`0x140359f80` invokes mode update and game simulation jobs; native app-driven
server tick uses `0x140361d80` instead.

## Remaining boundaries before any implementation

- Find whether a module callback reachable during native app startup creates
  a manager and selects a mode despite the stub. The creator scan is bounded,
  not proof about all possible aliases/indirect calls.
- Verify actual runtime transport selection. Section 9 resolves the module
  producer and alternate OS socket branch; no online-auth or externally
  reachable-socket conclusion follows from constructor success alone.
- Recover the missing server-init responsibilities: server context creation,
  spawn descriptor, dedicated byte, static asset loading, manager/level start,
  mode construction, and tick integration. These are separate requirements.
- Validate startup behavior at runtime only after an explicit experiment is
  designed. This audit performed no launch, REPL call, or memory mutation.
- Keep renderer/resource dependencies separate from the existence of a
  Dedicated pacing object. The latter can be reached while the client exists.

## 9. Bounded follow-up: actual module transport producer

The normal factory inventory identifies the concrete transport-producing module:

```text
factory140a35bc0 ->14906ee10 ->ctor140a2e330
  module vtable1447a5a50
  server hook+1d8 =140a355e0
    ->140a2e720
      ->140b82990(spawnDescriptor, hookOutput)
```

`0x140b82990` stores its selected transport in `this+0x178` and, when the
hook output is nonnull, **writes it to `hookOutput+8`**. This is the previously
unresolved producer consumed by `0x142575c00`.

The selection conditions are explicit:

- If spawn `+0x31 != 0` or `+0x2c != 0`, choose memory transport
  `0x14b698650` (alloc0x30, vtable `0x1448a9370`).
- Otherwise resolve a level config through `0x1425fd510` / `0x140b80850`.
  If its optional gamemode string matches and its byte `+0x24` is set, choose
  the same memory transport.
- Otherwise choose `0x14b699290` (alloc0x38, vtable `0x1448a9400`). The
  dedicated byte `spawn+0x2e` is stored separately; it is not the direct test
  selecting these two transports.

The alternate transport's slot `+0x10 = 0x1413720d0` parses the address and
selects `transport+0x30` if supplied, otherwise global `0x1455909f0`, whose
default object is `0x145590a00` (vtable `0x1448a9060`). Its socket factory
slot `+8` is `0x1413700f0` -> `0x14b6941e0`, allocating a 0x280 socket with
vtable `0x1448a9428`.

That socket's bind/init slot `+0x98 = 0x1413722f0` uses an embedded platform
socket at `+0xb8`, vtable `0x144f02938`. It configures `(2,2,0x11)` through
slot `+0x70`, then invokes platform `+0x48` and `+0x50`:

- Create: `0x1432f0d60` -> `0x150fcb760`; call at `0x150fcb77d` through
  import slot `0x15285bbd8`, passing those three integers, saves the returned
  handle and compares it with `-1`.
- Bind: `0x1432f0ab0` forwards to platform slot `+0x58 = 0x1432f09e0`.
  Call at `0x1432f0a3f` through import slot `0x144666158` passes
  `(socketHandle, sockaddrCopy, 0x1c)` and tests zero for success.

These are the concrete **OS socket/bind boundary**. Naming the unresolved
imports `socket` and `bind`, and `(2,2,17)` as AF_INET/SOCK_DGRAM/IPPROTO_UDP,
is a strong signature-based inference; their live exported identities were
not read in this audit. A module can also override the platform socket factory,
so this is the verified default alternate branch, not a live transport claim.

The inventory was used to locate this producer, not to claim every returned
module vtable was exhaustively classified. Some factory bodies initialize
unrelated helper vtables, and short module tables must not be indexed beyond
their actual end. Only the concrete producer chain above was promoted from
the candidate scan into a conclusion.

## 10. Bounded follow-up: common-init callback is registration

The indirect call in `0x1425fffc0` is now resolved. Game base constructor
`0x1507c99f0` allocates 0x690 and invokes `0x1507fac70`; it publishes the same
object at `0x1460b0220` and `0x1460aef20`. Its primary vtable is `0x144ed09f0`.
Slot `+0x10 = 0x14301cf90` -> `0x15080f690` **only appends the supplied
listener pointer to the vector at `+0x58/+0x60/+0x68`**, growing/copying it if
needed. It does not synchronously bootstrap a server.

The registered listener `0x145700620` has vtable `0x144e055d8`; its first
three slots are `0x140359060` no-ops. Slot `+0x18 = 0x1425fa8e0` ->
`0x14ec28290` marks listener `+0x11`, optionally performs asset work when
`listener+0x10` (the stored isServer) is zero, then calls qualifying modules'
slot `+0x180` with `!isServer`. This is a later module phase, not the immediate
registration call. Its invocation timing and module overrides remain a
separate boundary. No additional Ghidra metadata mutations were made during
this follow-up.

## Headless existing-hosting follow-up: suppressing local replication

This follow-up preserves the working hosting and Blaze path. Static analysis
supports installing the already-existing `hostlocal noconnect` behavior before
the initial local menu server starts, alongside `GameRenderSettings.Enable=0`.
It does not establish successful authentication or hosting under that startup
configuration; those remain runtime checks.

* Client vtable `0x1447a6f30`, slot `+0x60`, selects
  `0x142597b40` / `0x14e9cecb0` (`UpdateStartServerState`). Once its readiness
  guards pass it calls `0x14259a5d0` and returns state **6**. This is the
  generic state-5 start-server route, not a map-specific helper.
* `0x14259a5d0` invokes the server creator through `client+0xe8`, slot zero,
  then unconditionally calls `0x14255ee60` at **`0x14259a884`** to connect the
  local client. That is the exact call already skipped by `noconnect` in
  `dll/runtime/host_commands.inc`. Applying that behavior before startup
  covers an initial menu server using this native state-5 route as well as
  later explicit hosting. It leaves server creation intact.
* Between creation and local connection, the function checks `client+0xb8`.
  If null it invokes creator slot `+0x70` to start server level loading.
  Renderer analysis independently established that `Enable=0` sets
  `client+0x98=1` and suppresses BFUISystem construction via the client UI
  initialization predicate. Thus a null UI interface has an existing load-kick
  route; it is not inherently a reason for the server to wait for UI.
* State dispatch `0x14259e5d0` handles all client states. Its state evaluator
  `0x14259e280` has the state-6 idle/disconnected error-production branch at
  **`0x14259e2f2`**, already bypassed by `idlebail`. This keeps dispatching
  state 6 through client vtable slot `+0x50`.
* That slot is `0x142597d80` (`UpdateWaitingForLevel`). With no pending level
  records (`client+0x2b0 == 0`) it returns **6** immediately. It only enters
  client level-loading preparation and returns **7** after a queued level
  transition. This idle branch has no UI manager access. Avoiding connection
  should prevent the local network replication that reached the reported
  `0x14259d0c0` crash chain; this is an inference from the call boundary and
  crash evidence, not proof that all other UI consumers are absent.

The actual `DsTick` in `dll/runtime/blaze.inc` has **no client-state-12 gate**.
Its entry hook is at `0x14259e5d0`; `DS_WAIT_CLIENT` waits for the captured
client Blaze Hub, then later states require the client's GameManagerAPI and
adapter. Only the separate window-minimizer thread tests state 12.
`CmdHostLocal` also has no state-12 requirement: after updating settings it
calls `0x142592690(client, 4, oldState)` directly. The startup-state handler
selects the configured level and publishes its start message, so a client
parked in state 6 is not rejected by our existing hosting command.

The outstanding risk is **service initialization timing**: this bounded trace
does not establish that the client Hub, authentication callback, API and
adapter all initialize when the initial menu never replicates to the local
client. Keeping the dispatcher running is necessary but does not by itself
prove those prerequisites. Verify those objects and server load completion
in the first headless run, rather than treating absence of a window or crash
as sufficient success.

`ClientSettings.LoadMenu` is at `+0x153` (record `0x145f40750`, common cached
pointer `0x14575a3f0`). A bounded review of 21 functions referencing that
cached pointer did not find a direct read of this field; this does **not**
prove it is unused. Startup handler `0x142592690` actually gates its normal
configured-level message branch on `SkipFastLevelLoad` (`+0x16c`) and
`client+0x421`, not a directly visible LoadMenu read. No recommendation to
change LoadMenu or the entity execution realm follows from this review.

### Client Blaze Hub acquisition after headless startup

The parent subsequently observed a stable headless startup parked in client
state 6, with renderer/device/FlowManager globals null and the startup server
loaded. The remaining `DS_WAIT_CLIENT` stall was acquisition: the existing
auth-code hook had not run, so `g_dsClientHub` stayed null. These are reported
live observations from the parent, not a new live experiment performed here.

Static checks establish:

* `DsTakeHub` validates `hub+0xbd8 == image+0x4846cd0`. That constant is the
  string **JobScheduler**, assigned by Hub initialization `0x14a6ccdf0`; it
  is not a vtable. `CtxProbeRetry` only retries the RPC context hook and does
  not discover the Hub.
* The `cfg: ... hub svc` log names an **EADP** service. Its vtable is
  `0x1448e5ed8`, constructor `0x141626b80`, and EADP Hub pointer is at `+0x18`
  (expected Hub vtable `0x1449ef790`). This is a different object from the
  Blaze Hub required by `DsTakeHub`. `CfgFindOwner` locates
  `ClientSessionModuleImpl`, vtable `0x1448ea640`, constructor `0x141680510`;
  its `+0xa0` field stores that EADP service constructor argument.
* A native getter for the **Blaze** Hub is `0x14160e990`. It reads a manager
  from its argument `+8`, searches the ordered service map with sentinel at
  manager `+0x2e0`, root at `+0x2f0`, and type key **`0x145fb69a0`**. Map nodes
  contain key `+0x20`, service pointer `+0x28`, children `+0` / `+8`. On a
  matching node it returns **service `+0x98`**. The same relationship is
  independently present in `0x142a901a0`, `0x142a8f550`, `0x142a8f650` and
  `0x140d4edb0`. Getter `0x142a89880` retrieves service `+0x90` instead.
  The stable global/root leading to this manager remains unresolved.
* Parent marker scans found one validated client Hub, with primary vtable
  `0x144846a48`, secondary vtable `0x144846a70`, populated API `+0x60`,
  connection manager `+0x768`, user manager `+0x798`, and client type
  `+0x534 == 0`. Other marker matches were noise. One apparent owner obtained
  by subtracting `0x98` from a pointer-reference address had vtable
  `0x1457074b8`; this was rejected: constructor `0x1427455f0` constructs a
  **24-byte handle**, so a Hub found `0x98` later is coincidental.

The ordinary initialization thunk `0x141137840` targets real function
`0x14a6cc040`; its one ordinary caller is the verified wrapper
`0x14f7bddc0` (valid prologue, call at `0x14f7bdddf`, return at
`0x14f7bdde8`). Its incoming conditional branch at `0x151d217f8` enters
obfuscated code outside recovered function boundaries, so this path did not
resolve the owner. Capturing successful client Hub initialization would be an
alternative to waiting for login, provided the hook is installed before the
client Hub is constructed. No fallback or new hook was implemented. Work
paused when the user requested that the test game be stopped.

### Resumed investigation: stable root resolved, login trigger still separate

After the user restarted their backend/game, the stable root was resolved:

```
owner = [image + 0x5bdd6b0]
require [owner] == image + 0x47b0b48
manager = owner + 0x90
tree sentinel = manager + 0x2e0 = owner + 0x370
tree root = [manager + 0x2f0] = [owner + 0x380]
find exact node key (node+0x20) == image + 0x5fb69a0
service = [node + 0x28]
client Blaze Hub = [service + 0x98]
```

Constructor `0x140ac57f0` publishes `0x145bdd6b0`, sets vtable
`0x1447b0b48`, and constructs the embedded OnlineManager at `+0x90`.
Getter `0x140ad4660` simply returns the global. Initialization
`0x140ad36e0` passes `owner+0x90` to context constructor `0x140ac5a10`;
that builds the `0x1448e5bf0` service-directory interface whose getter
`0x14160e990` performs the map lookup above. The same map also contains
derived key `0x145c23150`, used directly in `0x140ad36e0` to obtain the
same service and its Hub. Parent live reads confirmed both keys point to
the same initialized service (vtable `0x1447f5c10`) and client Hub.
The global can also hold a smaller offline implementation (constructor
`0x140ac5700`, vtable `0x1447b0ad0`), so validating the online owner vtable
before reading the map is necessary. Destructors clear the global.

This resolves **acquisition**, not why automatic player login stopped.
The user explicitly requested that latter distinction be investigated.
The static authentication chain is:

1. A native connect request reaches service virtual slot `+0x50`,
   `0x140d4bcf0` -> `0x149adb460`, with mode 1 or 2. It either defers on
   platform network readiness or calls `0x14f831aa0` -> `0x142a94980` on
   the controller at `service+0x90`.
2. `0x142a94980` changes controller state `+0x10` from 0 to 1, queues the
   user, and connects the Hub connection manager if needed. Controller
   vtable `0x144e50510`, slot `+8 = 0x142a927f0`, selects state 2 through
   `0x142a95910` when connected.
3. State 2 requests **IdentityParams**. Completion `0x142a93e80` requires
   a nonempty connection-manager identity string and a `redirect_uri`
   response entry, stores those strings in auxiliary object
   `[controller+0x20]` at `+0x20` / `+0x38`, then selects controller state 3.
4. `0x142a95820` / `0x142a94980` require an eligible user, idle user-login
   state, no pending auth-code request, and nonempty identity strings before
   calling `0x142a915a0`. That function sets user-record `+0xc` pending and
   submits the platform auth-code request using `0x14f803d10` and
   `0x14f799b90`, with completion `0x142a93cf0`.
5. Successful completion `0x142a93cf0` clears the pending flag, changes the
   per-user login object's `+0x74` from 0 to 1, and calls LoginManager
   virtual `+0x30 = 0x1411f9510`. This retrieves the current LoginState from
   the state machine at LoginManager `+0x138`, then calls state `+0x30`.
   That function, `0x1411f88f0`, forwards to state `+0x38`, namely
   **`0x1411f8490` -> `0x14aded1b0`**, the existing `DsAuthCodeHook` site.

Parent live instrumentation confirmed the native Blaze service update
`0x140d4cef0` was already executing repeatedly under headless mode; lack of
general service pumping was therefore ruled out for that run. The controller
was observed in state 0 with default `+0x14 = 0xffb87f9f`, but this is **not
proof no request ever occurred**: failure callback `0x142a92800` writes state
0 on nonzero connection error, and controller virtual `+0x10 = 0x142a92c80`
also writes state 0. Both call `0x142a923b0`, which translates/reports the
error and resets `+0x14` to `0xffb87f9f`. Its symbolic enum name remains
unresolved. The exact absent menu/UI trigger or earliest failed transition
has not been established by this subtrace; it must not be replaced by an
assumption that discovering the already-initialized Hub explains login.

An additional discriminator is the controller's pending-user vector at
`+0x28/+0x30/+0x38`. Parent observed **all three pointers null**. The initial
connect branch of `0x142a94980` first calls `0x14f83e700`, which allocates at
least one 16-byte user record when this vector is empty, then advances to
state 1 and connects. The examined error-reset path does not free this
vector, and successful state-3 processing only resets its end to its begin,
retaining the allocation. Thus the all-null vector is stronger evidence
that no request reached this controller's initial-connect branch during its
current lifetime. Object reconstruction or another untraced freeing path
would need to be excluded before treating this as complete history.

The secondary message route `0x142a8c810` handles message subtype
`0x70f40225`: operation `message+0x48 == 0` invokes `0x142a77890` using mode
`message+0x4c`, while operation 1 invokes `0x142a77840`. The one located raw
direct caller of message-base constructor `0x1443c1320`, `0x1415ec490`,
publishes operation **1**, so it does not establish an automatic startup
connect request. Generated/data-driven publishers were not exhaustively
excluded.

### ClientSession phase and attempt-history audit

Parent observed the current `ClientSessionModuleImpl` instance at
`0x4b869c20` with phase `+0x188 = 0`, attempt count `+0x1e8 = 0`, and
user id `+0x270 = 0`. The constructor `0x141680510` installs vtable
`0x1448ea640`, initializes phase/count to zero, and separately initializes
status `+0x150 = 1`. These two status fields must not be conflated.

| Function | Phase/count transition |
| --- | --- |
| `0x1416b5290` (public vtable `+0x08`) | Sets status `+0x150 = 2` and constructs deferred connect work; no phase write here. |
| `0x1416b5b50` (connect sequence) | Writes phase 2 immediately at `0x1416b5b79`; uses attempt count to compute retry delay. |
| `0x1416788f0` | Writes phase 1 at `0x141678956`, then calls online-extension vtable `+0x30`. |
| `0x141678060` | Writes phase 3 at `0x1416780a3`, increments count at `0x1416780b0`, assigns user id, then calls online-extension vtable `+0x08`. |
| `0x141699b20` | Writes phase 4 at `0x141699b52`. |
| `0x14168e840` | Writes phase 5 at `0x14168e86c`. |
| `0x14168ecc0` | Writes phase 6 at `0x14168ecfa`. |
| `0x141687550` | Writes phase 7 and status 3, copies session result fields, then resets attempt count to zero at `0x141687651`. |
| `0x1416b7c40`, `0x1416c8d80` (disconnect methods) | Set status `+0x150 = 4`; no phase/count reset in either body. |

A raw instruction-displacement write scan over normal code
`0x1415d0000..0x1416e0000`, followed by decompilation of matching functions,
found the constructor as the only phase-zero writer for this type. Other
zero writes to displacement `0x188` in that range belong to different
classes' vector construction. Therefore **attempt count zero alone is not
historical proof**: completion resets it. Phase zero together with count
zero is evidence that the connect sequence has not been entered on the
current object, since its entry itself writes phase 2. The examined normal
early-failure/disconnect paths do not explain restoration of phase zero.
This is a bounded static conclusion, not proof against object reconstruction,
writes through an adjusted pointer, or code outside the inspected region.
Also distinguish a connect request whose deferred work has not run from a
request that never occurred; public entry changes the separate status field
before the sequence executes.

Evidence caches: `/tmp/session-phases.json`,
`/tmp/session-reset-audit.json`, `/tmp/session-field-writes-expanded.json`,
and `/tmp/session-connect.json`.
