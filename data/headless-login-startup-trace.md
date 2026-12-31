# Headless login: startup and online update trace

This follow-up separates client level progression, online service pumping, and the request that starts authentication. It does not identify the complete upstream menu/entity trigger by itself. Addresses refer to the supported image at preferred base `140000000`.

## Client state is not itself a login request

`14259e280` dispatches client states through the primary client vtable `1447a6f30`. State 6 invokes `+50 = 142597d80` (`UpdateWaitingForLevel`). Its first substantive gate is `client+2b0`: zero pending level entries returns 6 immediately. The existing early `noconnect` patch prevents the initial local connection that would supply client level records; `idlebail` suppresses the idle-link error branch. This accounts for the parked state, without establishing an online-login requirement for state 12.

After a level record exists, state 6 performs preparation, notifies client UI if present, removes the record, and returns 7. State 7 invokes `+80 = 142597ad0`, waits on server-creator `+60` unless game type is 3, then calls creator `+28`, performs `14259a360`, and returns 8. State 9's updater `142597fe0 -> 14e9d0aa0` normally returns 9 (or 13 for the two exit flags); later progress is message-driven.

State 12's update virtual is `+90 = 141429430`, which merely returns its incoming state argument. There is no login call in that updater. Entering state 12 uses `142592690 -> 142592330`: it calls client UI `+50` if present, player component callbacks, telemetry, and publishes message class `a23a0e7c`, id `d12a7757`. OnlineRoot's examined handler `140ad6300` subscribes that class but has no case for this message id. Its constructor `140ac57f0` subscribes classes `9c775c5c`, `43fba85e`, `0d7638b3`, `daa58eaa`, `a23a0e7c`, and `24fe118f`; client-state-change message class `dabbbbab` (constructor `1442a77e0`) is not among them. Thus these examined functions do not support a direct numerical state-12 login gate.

## Online services continue to have a separate update route

The BF gameplay module has vtable `1447a5a50`. Its `+1a0 = 140a35f80` calls `140a450a0(module+c0)` when that object exists. `140a450a0` immediately calls its online-root pointer at `this+8`, virtual `+10`, at `140a450e8`.

For real OnlineRoot vtable `1447b0b48`:

- `+8 = 140acf4b0` calls `142a772d0(root+90)`, which iterates the service vector at manager `+5a8..+5b0` and invokes each service's virtual `+40`.
- `+10 = 140acf420` calls `142a78150(root+90)`, which invokes the same services' virtual `+48`, auxiliary services' `+30`, and queued work. It also calls `142a7d140` for platform poll work and `1415ebde0` for another service.
- These two root methods gate on `14092f4b0`, which tests global `145bc2c00 == 1`; the `+10` method additionally requires global client context `145f31400` nonnull. Neither method checks client state, GameRenderSettings.Enable, HWND, or focus.
- `+18 = 140ad5040 -> 140ad8680` performs controller status-3 work and also has no HWND/focus check in the examined body.

The parent subsequently verified this route live: a temporary trace at service update `140d4cef0` recorded over 1000 calls, return address `142a78234`, with stack frames including `140acf488` and `140a450e8`. The parent restored the exact original trace bytes. This is parent-supplied runtime evidence, not an experiment performed by this subagent. It rules out absence of the service pump in that headless run.

## High-level request candidate, handed to the entity trace

`1415e4c20`, virtual `+8` of interface vtable `1448e4f20`, checks existing manager connectivity via `142a763d0` and the Blaze service via `14f82dd60`. If not already connected, its guarded promise path sets `this+a8` and invokes `142a77890(manager=this+18, mode=2, user, default, 0)`. The same call appears in helper `1415e2470`. `1415e7760` invokes mode 2 when its result flag is true; its false path records an error and completes the promise. `1415e5680` uses mode 0 for the disconnect path. The interface constructor/destructor references are in `1415dda30` and `1415defa0`. The UI/entity agent was given this interface to trace its initiator.

A separate tempting lead was excluded: Enable zero suppresses the first predicate-controlled callback in `140a49e20`, client `+578`, as well as the BFUI factory at `+598`. The first callback resolves through `149f6cae0` to `140e26de0 -> 140ddc770`, which performs locale selection (`EAGameLocale`/registry), not the online login request. The same predicate bypasses Origin availability/account checks, but no login-initiation call was demonstrated there.

## Limits

The no-focus explanation is unsupported by the observed active service pump. The missing high-level request remains the relevant distinction: service construction and updates do not automatically call the mode-2 connection request. This report alone does not prove which omitted menu entity initiates it, and does not recommend forcing client state 12 or reconstructing GPU-dependent UI.

## Alternative-trigger audit of native manager requests

An executable-section byte scan for all direct E8 calls and E9 jumps targeting `142a77890` in the unwrapped PE found exactly the same eight calls as Ghidra's xrefs, and no direct tail jumps. A whole-PE scan found no preferred-image qword pointer to this function. This checks direct machine-code references, not arbitrary computed calls or generated messages.

| Call site | Owning function | Requested mode / implication |
|---|---|---|
| `1415e4ea3` | `1415e4c20` | Mode 2, OnlineExtensionServiceImpl login/promise path |
| `1415e249d` | `1415e2470` | Mode 2, helper for the same extension-service operation |
| `1415e7794` | `1415e7760` | Mode 2 when its callback success flag is true |
| `1415e56bc` | `1415e5680` | Mode 0, disconnect path |
| `142a7694f` | `142a76900` | Mode 0, error/disconnection notification handling |
| `142a76d49` | `142a76c90` | Mode 0, service-error handling; success records existing pending mode instead |
| `14f7f159d` | `14f7f1420` | Mode 0, message `ae2e49f8` with user-state operation 1 |
| `142a8caee` | `142a8c810` | Variable mode from request message `70f40225`, operation 0 |

The lifecycle agent independently checked the known request-message publisher: constructor `1443c1320` has one located direct caller, `1415ec490`, which publishes operation 1. The handler routes operation 1 to `142a77840`, rather than the connect-request function `142a77890`. A generated asset/message path could still construct operation 0; the direct-code publisher search cannot exclude that.

No directly located constructor or automatic update caller starts a fresh mode-1/mode-2 connection independently of the OnlineExtensionService request path. Combined with the live active service pump and default/zero request state reported by the parent, this supports tracing an absent high-level request rather than changing focus or forcing client state 12. It still does not prove that no earlier attempt ever occurred: error/reset paths can return state to zero.
