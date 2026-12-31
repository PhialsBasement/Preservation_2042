# Headless client hosting: UI lifecycle and the observed crash

Static follow-up, 2026-09-18. Addresses are absolute VAs for image base `0x140000000`, checked in `bf2042_live_image.bin` and offline `BF2042_unwrapped.exe`. No game state was changed for this research. Two missing Ghidra functions, `0x140df3410` and `0x140df46e0`, were defined after checking their actual entries and vtable references. This report supersedes the unresolved UI callback/initialization questions in `dedicated-trace-render.md`.

## Closed cause: Enable disables BFUISystem construction

The failure is not merely an absent game-render module. Early `GameRenderSettings.Enable=0` also causes the client to omit BFUISystem construction. The existing client network/content path can nevertheless activate a `DiceUIFlowStateListenerEntity`, whose initialization assumes the FlowManager singleton exists.

| Step | Concrete evidence |
|---|---|
| Platform capability reports Enable | Global `0x145729c30`, constructor `0x14fd74030`, vtable `0x144e83060`; virtual `+0x20 = 0x142c8b730 -> 0x14fd88a30`. The latter reads GameRenderSettings `+0x16c` at `0x14fd88a4c` and writes the output byte. |
| Client latches the inverse | Base client constructor `0x14258ab50` invokes that platform slot around `0x14258b009` and stores `client+0x98 = (outputByte == 0)`. |
| Callback registration still happens | UI module `+0xa8`, `0x140e28130 -> 0x149f6cae0`, obtains the client and registers callback `0x140e1efb0` in `client+0x598` (function address at `0x149f6cbc7`, destination at `0x149f6cbf5`). Registration does not mean invocation. |
| Client consumes the callback conditionally | Derived client vtable `0x1447a6f30`, slot `+0xb8 = 0x140a49e20`. It calls base initialization `0x1425986a0 -> 0x14e9d70b0` unconditionally, then gates UI construction on virtual `+0xe0`. |
| Predicate | `+0xe0 = 0x142596420 -> 0x14e9b8be0`: false if `client+0x98 != 0`; otherwise returns `!0x143003ad0()`. That thunk's target `0x1422693b0` tests EntitySettings.ExecutionMode `+0x44 == 1`. Thus the UI predicate is `client+0x98 == 0 && ExecutionMode != 1`. |
| UI assignment | Predicate false at `0x140a49ee5` passes null to `0x14e9db660`. True calls the callback invoker at `client+0x5b0`, with storage `client+0x598`, at `0x140a49f2d`, saves the wrapper at `client+0x5b8`, gets its UI object, and passes that object's secondary interface to `0x14e9db660`. That function stores/refcounts the interface at `client+0xb8` and attaches input devices when nonnull. |

This closes the first missing lifecycle step: for early Enable=0, BFUISystem is never constructed. Its asynchronous resource load is not the first failure.

## Lifecycle that exists only when UI is constructed

`0x140e1efb0` allocates a `0x58`-byte wrapper (vtable `0x1448107b0`) and a `0xdd0`-byte BFUISystem via `0x140de4040`; primary vtable is `0x14480c3d0`, secondary interface at `+8` uses `0x14480c4d0`. It invokes primary virtual `+0x38`, `0x140ded8a0 -> 0x149e9fd90`.

The BFUISystem state callback `0x149e7cf20` starts a bundle load from settings `+0x60` through `0x142e7eec0`, polls with `0x142e803f0`, and stores completion result `0x142e7f540` into `BFUISystem+0xba0` at `0x149e7d00a`. That byte starts at zero in the constructor.

`0x140debb30` runs from BFUISystem methods `+0x90 = 0x140df3410` (call `0x140df36e6`) and `+0xb0 = 0x140df46e0` (call `0x140df4832`). Once `+0xba0` is true, it resolves the UI resource into `+0x810` and calls `0x141d0be30`. That creates the FlowManager through `0x141d1b710`, publishing singleton `0x145e3bbc0`. The manager is one of the objects owned by BFUISystem's collection at `+0x798`.

Forcing only the callback or the manager is not established as a GPU-independent solution. The startup agent inspected BFUI construction/base initialization and found no direct GPU call there, but callback `0x140e1efb0` also constructs render adapters through `0x142f33180` and `0x142f42170`, whose full dependencies remain unverified. No direct GPU requirement should be claimed as proven; the unvalidated resource/render lifecycle is the actual limitation.

## Listener identity, realm filtering, and exact failure

The runtime entity has vtable `0x14492cb60` and native type record `0x145e3b7e0`; reflected wrapper registration `0x14021b280` binds that native record to the literal `DiceUIFlowStateListenerEntity` at `0x14492cd60`.

Its activation callback `+0x88 = 0x141d14f70` reads singleton `0x145e3bbc0` and calls `0x141d281b0(manager, entity+0x38, *(entity+0x30)+0x20)` without checking the manager. With nonzero event IDs, this calls `0x141d1c3c0(manager+0x68, &ids)`. The instruction at `0x141d1c3e0` reads `[rcx+0x10]`: absent manager gives `RCX=0x68`, address `0x78`, matching the failed run. Generic activation `0x1422b6300` dispatches `+0x88`; `0x14ea44fe0` iterates entities and reaches that dispatcher.

The parent agent supplied the saved failed-run stack: client network/update `0x14259d0f7 -> 0x142a31be0 ... 0x142a0b7db -> 0x14f721323 -> 0x14232d565 -> 0x14ea45085 -> 0x1422b632f`. This is evidence for the observed client replication route, not evidence that every possible activation route is covered.

The data object's realm can now be named concretely:

- Data copy constructor `0x141d488d0` installs vtable `0x14492fd78` at `0x141d488ff`.
- Data vslot `+0x20 = 0x143d7db00` returns zero.
- Enum name function `0x144037ce0` explicitly maps zero to `Realm_Client`, one to `Realm_Server`, two to `Realm_ClientAndServer`, three to `Realm_None`, and four to `Realm_Pipeline`.
- Generic entity creation helper `0x1422ce720` invokes data vslot `+0x20` and rejects the entity when that result equals its first argument (the excluded realm), or equals three.
- Child spawn `0x1422c8ac0` supplies exclusion `(creationDescriptor+0x20 == 0)`. Thus a nonzero descriptor field excludes client-only data, while a zero field permits it and excludes server-only data. Client-specific callers `0x141355920` and `0x142bb67d0` explicitly call `0x1422ce940` with exclusion one, then that helper calls `0x1422ce720`.

This supports suppression of this particular client-only entity in the normal server entity graph. It is not an exhaustive audit of all UI entity types, all factory call sites, or every possible descriptor producer.

The earlier report's separate “realm gate” interpretation requires correction: factory `0x141d16310 -> 0x14c878dc0` calls **data vslot +0x10**, compares its boolean result with creation descriptor `+0x121`, and rejects a mismatch. For this data type, that virtual method is `0x143e819a0`, returning false. The meaning of descriptor `+0x121` remains unidentified. This comparison must not be used as the evidence for realm filtering. The proven realm check is the data `+0x20` path above.

## Candidate change and limits

The smallest coherent candidate is to keep early Enable=0 and move the **existing hosting mode's local-client connection suppression** early enough to precede initial menu replication. This avoids activating the client entity graph whose UI lifecycle was intentionally omitted.

The lifecycle agent established that state-five handler `0x142597b40 -> 0x14e9cecb0` calls `0x14259a5d0` and then selects state six. Existing `noconnect` site `0x14259a884` is an unconditional local-connect call after native server creation. Existing `idlebail` at `0x14259e2f2` leaves state-six handler `0x142597d80` returning six while `client+0x2b0` (pending level count) is zero. The existing DsTick hook `0x14259e5d0` runs independently of state twelve; the state-twelve check belongs to window minimization. These are the existing hosting mechanics under investigation, not the stubbed native dedicated game-init path.

Static evidence supports this candidate against the observed failure: no initial local connection means no observed client replication activation, and normal realm filtering excludes this listener from server entity creation. Runtime validation still must establish that Hub/API/auth startup progresses without initial menu entity flow and that later map hosting does not re-enable local replication or hit another missing client subsystem.

A single null check in FlowManager lookup would only bypass one consumer; it does not repair the missing BFUISystem lifecycle. Forcing BFUISystem construction would require additional validation of its render adapters, bundle completion, resource dependencies, updates, and teardown. The no-local-client route avoids needing that reconstruction.

Window creation remains an independent issue: Enable=0 can suppress the renderer/device and UI while an OS window still exists. A missing or visible window alone does not establish hosting success. A synthetic-window substitution also needs independent validation of input and OS-window consumers; this UI trace does not establish that those consumers are disabled.
