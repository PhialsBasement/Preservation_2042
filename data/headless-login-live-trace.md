# Headless login stall: live evidence

2026-09-18, launch whose REPL log begins 11:03:40. Addresses below belong to
that process; static VAs use image base `0x140000000`.

## What is running

`clientstate` reports client `0x4b6f47d0`, state 6 (`WaitingForLevel`). Its
pending-level count at `+0x2b0` is zero. The startup-level server is loaded
(loadstate 7), while `dedihub` reports `wait-client`, with its client/server
Hub and game pointers all zero. Those are the custom bootstrap's cached
pointers, not evidence that the native client Hub does not exist.

The native graph is already constructed:

| Object | Live evidence |
|---|---|
| OnlineRoot | `[0x145bdd6b0] = 0x4b807f30`, vtable `0x1447b0b48` |
| OnlineManager | Embedded at root `+0x90 = 0x4b807fc0` |
| Service-map root | Root `+0x380 = 0x4b808328` |
| Blaze service | Node `0x4b8083b8`, key `0x145fb69a0`, value `0x4b81a8a0`; vtable `0x1447f5c10` |
| Alternate service key | Node `0x4b808388`, key `0x145c23150`, same service |
| Client Blaze Hub | Service `+0x98 = 0x4b81a9d0`, primary vtable `0x144846a48` |
| GameManager API | Hub `+0x60 = 0x4b863580` |
| Connection manager | Hub `+0x768 = 0x4b81b670` |
| Login controller | Service `+0x90 = 0x08ad0f00`, vtable `0x144e50510` |

This is a deterministic native owner chain. No heap scan is required to
resolve the Hub once the online root and service map are initialized.
An implementation must validate the root vtable: the same global can hold
the smaller offline stub, whose layout is different.

## The online service pump is alive

A temporary register capture at the verified entry `0x140d4cef0` (Blaze
service virtual `+0x48`) recorded **1,183 calls**, all with
`RCX = 0x4b81a8a0` and return address `0x142a78234`. Captured callers include
`0x142a7d149`, `0x140acf488`, and `0x140a450e8`.

Evidence file in the game directory: `2042cap-110340-20260918.bin`, direction
80, 512-byte register/stack records. The complete capture is 621,988 bytes,
including four preexisting direction-42 records. There are no direction-0
or direction-1 Blaze frame records in that capture.

The diagnostic hook was removed by restoring and reading back the exact
original nine bytes `40 53 48 81 ec 50 01 00 00`. No native engine function
was manually called for this trace. No source or deployment changes were
made during the login investigation.

`0x140d4cef0` calls `0x142a95b80`; that pumps the native Hub through
`0x1411369b0` when service `+0x90`, `+0x98`, and byte `+0xa0` are nonzero.
All three conditions hold in this run. The observed stall therefore is
not explained by the entire online service update being skipped in state 6.

## Login request state

The live controller has:

- `+0x10 = 0`, `+0x14 = 0xffb87f9f`, `+0x18 = 0`.
- Pending-user vector begin/end/capacity at `+0x28/+0x30/+0x38` all null.
- Service pending-connect byte `+0xf5 = 0` and mode `+0xf8 = 0`.
- OnlineManager's one 24-byte state record at `0x08aa04e0` has its first
  four dwords zero and error/default field `+0x10 = 0xffb87f9f`.

Do not interpret controller state zero alone as proof that no request ever
ran: error callback `0x142a92800`, reset `0x142a92c80`, and cleanup
`0x142a923b0` can return it to that state and default error.

The null vector is stronger evidence. A connect request reaching
`0x142a94980` with mode 1 or 2 and controller state zero first calls
`0x14f83e700`, which allocates and queues the user before starting the
connection. The inspected reset path does not release that vector, and
successful state 3 drains it while retaining its allocation. The observed
all-null vector thus supports a missing request for this controller,
subject to the remaining possibility of controller reconstruction or an
untraced cleanup path.

The higher-level ClientSession object is also present at `0x4b869c20`:
phase `+0x188`, attempt counter `+0x1e8`, and user identity `+0x270` are all
zero. Its OnlineExtension pointer `+0x78 = 0x4b864600` has request-started
byte `+0xa8 = 0`. The inspected sequence writes phase 2 on entry at
`0x1416b5b50`, phase 1 before getting the user at `0x1416788f0`, then phase
3 and increments the attempt counter at `0x141678060` before invoking the
extension's login method. This places the current inactivity above that
sequence, rather than inside a pending auth-code request. Reset paths must
still be considered before treating a snapshot as complete execution history.

## Why our custom bootstrap remains idle

`DsAuthCodeHook` is currently the normal producer of `g_dsClientHub`.
`DS_WAIT_CLIENT` waits for that hook to discover the Hub before constructing
the dedicated Hub. Native Hub construction alone does not advance it.

The lower native chain is a request for online mode, controller connection,
`IdentityParams` retrieval, `PresenceGetAuthCode`, LoginManager virtual
`+0x30`, current LoginState virtual `+0x30`, then its auth-code virtual
`+0x38 = 0x1411f8490`, where the custom hook is installed. See
`dedicated-trace-lifecycle.md` for the detailed addresses and guards.

Finding the native Hub provides a possible server-bootstrap repair, but
does not itself explain which startup/UI request was omitted. The upstream
request trace is documented separately in `headless-login-startup-trace.md`.

## Native discovery live validation

The 11:36:05 launch used `blaze_discovery.inc` to acquire the native Hub/API
directly. At 11:36:06.039 it logged native discovery, at 11:36:06.784 it
invoked `TrustedLogin`, and at 11:36:06.845 it observed the dedicated local
user. `createGame` succeeded with error zero and the server entered the pool.
REPL reported dedicated state 11 (`parked`), game state 7, while the local
client remained in state 6. Renderer, graphics-device and FlowManager globals
remained null. Actual multiplayer map loading and a player join are still
separate validation steps.

Standalone discovery fixtures passed under isolated Wine with compilation
warnings treated as errors. The full production REPL DLL built with the two
previously known warnings. A broader REPL smoke attempt, with those warning
categories allowed, passed its unit executable but its isolated host could
not load the test DLL (`LoadLibrary` error 126); it did not pass the socket
smoke stage. The production DLL loaded and completed the live flow above.

The first player join test exposed a separate identity-queue dependency:
the old server launch claimed `kin-server-blaze role server`, but headless
startup never performs the ordinary menu-client login that consumes that
claim. TrustedLogin identifies itself directly and leaves the claim queued.
The spawned player correctly claimed `Phiality` (confirmed in its REPL log),
but ordinary login took the older server claim and set `server_client=True`.
Headless launches now omit that player identity claim. An isolated backend
scenario reproduced the old misidentification and verified that omitting
the server claim preserves `Phiality`, the player's tunnel port, and its
ordinary-player role while retaining the dedicated TrustedLogin identity.

## Headless multiplayer attempt, 2026-09-18 11:51–11:58

The first queue reached onGameReset for MP_Discarded, but the initial Flow
server could not unload. Client state 5 waits for creator+0x100 to become
null. Server shutdown function 0x1425771b0 waits on manager+0xe4 before
destroying its current level and +0xe5 before completing teardown; both
were zero because the local client never connected. Calling the verified
native acknowledgement 0x142571920 on the game thread let native teardown
finish. MP_Discarded then loaded with no renderer/device. The initial queue
had already timed out, so its late initGameComplete was rejected 0x50004.
The shim was returned from init-sent to parked after verifying SDK state 7.

A second queue loaded MP_Irreversible, reached DS_LIVE, got successful
initGameComplete/startGame callbacks, and wired Phiality as a real player.
Renderer 0x145f53c90 and device 0x14604d4b8 remained null. This did NOT
complete join verification: player initialization faulted at 11:57:33.223
with null read 0x141b6e353; the watchdog then reported a stalled game tick.
Gates 9 and 10 were online (mask 0x6e3) and each had two hits.

The native EADP service existed at 0x08ad0ff0 with vtable 0x1448e5ed8,
but its hub at +0x18 was null. No RPC ClientContext had been captured.
getPlayerInventory and getQuestDefinitions failed to open futures. The
RpcStubCall fallback lost the method slot and returned a generic empty
vector; quest continuation interpreted this as a hash map, dereferencing
its null bucket array. Typed fallback correction prevents that crash, but
real EADP/gateway/context initialization remains required for full hosting.

## Native EADP bootstrap live check, 12:18

Replaced the faulted server only; player and user-owned Blaze backend remained
running. New server Linux PID 588740, REPL 9996, admin 27281.
`bf2042_repl_server.log` records native EADP Hub/gateway initialization at
12:18:53.779: service `0x08b70ff0`, Hub `0x4ba8b550`, one connection, followed
by successful construction/destruction of a native ClientContext. Renderer
`0x145f53c90` and device `0x14604d4b8` remain null.

The new pre-pool readiness gate correctly holds at WAIT_LOGIN: the existing
heap discovery cannot find a RankService because no normal client request
has constructed one. This is a remaining bootstrap dependency, not a successful
RPC test. Native RankService construction is being integrated; config capture
and request completion are not yet verified in this run.

## Native gRPC round trips verified, 12:24

Server Linux PID 590623, REPL 9996, admin 27281. Player PID 576200 and
backend PID 556565 were preserved. Startup log:

- 12:24:33.849: native EADP Hub and one gateway connection ready.
- 12:24:33.850: native ClientContext factory validated; native config copy
  captured 30 release entries; native Rank service factory returned
  `0x08915310`, owning Hub `0x4ba8b550`.
- 12:24:35.944: returned to dedicated pool, shim PARKED, SDK state 7.

Five read-only requests completed through native jobs and response parsers
while parked, without a player-menu context (`0 seen`, captured copy absent):

| Request | Parsed response bytes | Error |
| --- | ---: | --- |
| getRankStatus | 41 | null |
| getPlayerInventory | 392120 | null |
| getQuestDefinitions | 3694708 | null |
| getPlayerQuests | 349195 | null |
| getStats | 3981 | null |

Player-specific requests named the hosted player. Counters: sent=5, failed=0, queue=0. Renderer and device
pointers remain null. EADP pumping now runs while an initialized headless
server is parked as well as during a match.

These manual calls establish real network transport and response parsing.
They do not exercise the provider promise conversion or player admission.
Config is captured but its per-level event has not fired before a new match
creates subscribers. The player was told the server is ready to queue;
full join and sustained play remain to be verified.

## Headless player join verified, 12:25

The user confirmed “im in!” after queuing Phiality. Live server is DS_LIVE
(state 15), SDK game state 131, MP_Orbital loaded at loadstate 7, lastErr=0.
Renderer and graphics device pointers are still null.

Startup-level unload was acknowledged automatically at 12:25:13.238.
The copied release config fired to the new level subscriber at 12:25:13.600.
Orbital completed loading at 12:25:16.451 and startGame followed at 12:25:16.505.

From 12:25:22.769 through 12:25:22.977, real inventory, stats, quest definitions,
quest progress, rank, and card-loadout responses arrived with null errors; each
provider promise resolved. A questComplete response also resolved at
12:25:24.710. Inventory notification polling continued successfully afterward.
At the first post-join check: sent=27, failed=0, queue=0; config have=1, fired=1,
30 entries. No fault/watchdog/error-message records were found in this run.

This verifies the requested headless hosting and player-admission path with
real gRPC providers. It does not establish long-duration stability or map
rotation coverage. The broader identity-claim redesign remains deferred.

## Correction: immediate falling on spawn

The user reported immediately falling through the map after the successful
connection, and confirmed the non-headless server did not have this issue.
The preceding join and gRPC results do NOT establish a functioning headless
level. The earlier claim that the requested hosting path was verified was
premature. Investigate the newly introduced early Render.Enable=0, initial
client-load omission, synthetic window, and shutdown acknowledgment against
the working non-headless baseline. The pre-existing loading-done write is
not itself a newly introduced change.

## Terrain collision fixed, 2026-09-18 afternoon

Cause: early Enable=0 left the server with no terrain heights. Static
geometry collided (mesh physics); terrain did not. Full trace and patch
table in `headless-terrain-collision.md`. Four shim patches:
`0x1431ff676` (full terrain system), `0x1515af00d` (ResourceRef, which
terrain depends on), `0x1431ff98f` and `0x150ca064a` (server-mode
terrain layers and node-load flag).

Live on MP_IwoJima before the last patch: 0 of 281 nodes loaded, all 1024
height tiles on one zero page. Live on MP_Cassava after it: 125 of 193
nodes loaded, 100 distinct height pages holding real heights, handler 0
`+0x14 = 1`, `[0x1460e8ba1] = 1`. The user confirmed the fix and reported
much less lag, consistent with the server no longer correcting a player
it simulated as falling.
