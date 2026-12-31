# BF2042 server command surface

Every server, match and player control command that survives in the retail
client image, with how to drive each one. Addresses are image based, with the
module at `0x140000000`. Settings commands (the tilde console) are excluded on
purpose: they are client side and worthless here.

Found by six independent sweeps plus adversarial verification: 147 verified
entries, 108 unique by address, 42 candidates rejected.

## The three ways a command is driven

1. **Controller method.** Call a method on a live controller object. The method
   builds a closure, checks a precondition, and submits to one of the object's
   task queues. This is what the in game admin UI does.
2. **Blaze component command.** The client sends a TDF request to Blaze
   component `0x0004` (GameManager). Since we implement Blaze, we both receive
   these and issue the server side ones ourselves.
3. **gRPC stub.** A unary call on `client.communitygames.CommunityGames`, which
   our backend terminates. Signature is
   `(this, unique_ptr<Request>*, context, callback)`.

The admin family rides one wire message, `sendAdminCommand`, whose type enum is
in section F.

## A. AdminCommandsControllerImpl

vtable `0x1448eaa30`, object size `0x408`, constructor `0x14167efc0`, factory
`0x1416b6920`. The constructor builds eight task queues at `+0x80`, `+0xd0`,
`+0x120`, `+0x170`, `+0x1c0`, `+0x210`, `+0x260`, `+0x2b0` (stride `0x50`), one
per queued command, which is what pins the table below.

| command | op | call this | arguments | queue |
| --- | --- | --- | --- | --- |
| shutDownEOR | `0x141695a20` | `0x1416c7e80` (slot +0x08) | `(this, req{serverId string, callback})` | `+0x80` |
| shutDownNow | `0x141697c10` | `0x1416c8240` (slot +0x10) | same shape | `+0xd0` |
| kickPlayer | `0x141690490` | `0x1416bdb00` (slot +0x18) | `(this, PlayerIdentity*, reason string*, serverId string*)` | `+0x120` |
| banPlayer | `0x1416880c0` | `0x1416b0dc0` (slot +0x20) | same triple | `+0x170` |
| unbanPlayer | `0x14168a250` | `0x1416c9df0` (slot +0x28) | `(this, PlayerIdentity*, serverId string*)` | `+0x1c0` |
| restartLevel | `0x141698550` | `0x1416c4c90` (slot +0x30) | `(this, req{serverId, callback})` | `+0x210` |
| startNextRound | `0x141698e50` | `0x1416c89c0` (slot +0x38) | `(this, req{serverId, callback})` | `+0x260` |
| startNextLevel | `0x141688fb0` | `0x1416c8600` (slot +0x40) | `(this, req{serverId, callback})` | `+0x2b0` |

Supporting calls on the same object:

| name | address | use |
| --- | --- | --- |
| refreshServerState / currentMapIndex | `0x1416bb120` (slot +0x48) | `(this, AdminState* out)`, reads the `currentMapIndex` and `factions` attributes, caches to `this+0x364` |
| generateCurrentServerInfo | `0x1416ba6a0` | fetches the server info blob, issued when `this+0x3b0` is zero |
| isLocalPlayerServerOwner | `0x1416bc830` (slot +0x50) | `(this) -> bool`, the permission predicate |
| isServerOwner | `0x1416bca90` (slot +0x58) | `(this, u64 personaId) -> bool` |
| serverId precondition | `0x1416ce210` | `(this, string* serverId) -> bool`, fills from `this+0x300` when empty, publishes an error when still empty |
| server info change handler | `0x1416c0d10` | populates `this+0x300` serverId, motd, ownerPersonaId, ownerNucleusId |
| event stream accessors | `0x1416ce8c0`, `0x1416ce4b0`, `0x1416ce590` | shared pointers at `this+0x3d8`, `+0x3e8`, `+0x3f8`, where failures publish |

**How to use.** Pass a non empty serverId string yourself rather than letting
the precondition default it, since that read is unlocked and races the change
handler. With a valid serverId the failure branch stays out of the way.

The message ids the ops carry: `0x18a8a` sendAdminCommand, `0x18a8b` kick,
`0x18a8c` ban, `0x18a8d` unban, `0x18a8e` restartLevel, `0x18a8f`
startNextRound, `0x18a90` startNextLevel, `0x18a91` generateCurrentServerInfo,
with response handlers in `0x1b199` to `0x1b19e`.

## B. CommunityGamesControllerImpl

vtable `0x1448eaf38` (13 slots), constructor `0x141681cb0`.

| command | op | call this | notes |
| --- | --- | --- | --- |
| sendAdminCommand | `0x141687990` | `0x1416b9340` | op id `0x134a3`, queue `this+0x428`, works off the server list at `this+0x88` |
| getFilteredGameServers | `0x141692070` | `0x1416bbc30` (slot +0x20) | op id `0x134a1`, queue `this+0x478`, takes a name string |
| periodicMessage broadcaster | `0x1416ccbe0` | `0x1416ccbe0` | recurring server authored broadcast, interval at `this+0x14`, timer `this+0x5b8`, queue `this+0x5d0` |

## C. Blaze GameManagerComponent, component `0x0004`

These are the game layer methods that speak component `0x0004`. The command
number is what goes on the wire, so our backend both answers and issues them.

| command | cmd | call this | request descriptor |
| --- | --- | --- | --- |
| createGame | `0x0001` | `0x141155650` | CreateGameRequest `0x145cdef90` |
| destroyGame | `0x0002` | `0x141157320` | `0x145cdf210` {gameId @0x10, reason @0x18} |
| advanceGameState | `0x0003` | `0x141152e60` | `0x145cdfd60` {gameId, newGameState} |
| setGameSettings | `0x0004` | `0x14116bdf0` | `0x145ce0030` {gameId, settings, mask} |
| setPlayerCapacity | `0x0005` | `0x14116c450` | `0x145cdfea0` {gameId, slotCapacities, teamDetailsList, roleInformation} |
| setGameAttributes | `0x0007` | `0x14116baf0` | `0x145ce0080` {gameId, attribute map} |
| setPlayerAttributes | `0x0008` | `0x14116c010` | `0x145ce0120` {gameId, playerId, map} |
| joinGame | `0x0009` | `0x141160540` | JoinGameRequest `0x145cdf350` |
| createGameTemplate | `0x000a` | `0x141155fd0` | `0x145cdf1c0` |
| removePlayer (kick) | `0x000b` | `0x141160a00` | RemovePlayerRequest `0x145cdf9e0`, `0xc0` bytes |
| cancelGameReservation | `0x0011` | `0x141153a90`, `0x141153610` | RemovePlayerRequest `0x145cdf9e0` |
| returnDedicatedServerToPool | `0x0014` | `0x14116b1d0` | `0x145cdfe00` {gameId} |
| leaveGameByGroup | `0x0016` | branch inside `0x141160a00` | same request plus groupId @0x28 |
| updateGameHostMigrationStatus | `0x0018` | `0x141161cd0` | `0x145cdf080` {gameId, hostMigrationType} |
| banPlayers | `0x001b` | `0x141606010` | BanPlayerRequest `0x145cdfa30` {gameId, playerIds list, titleContext} |
| joinGameByUserList | `0x001e` | `0x141160080` | `0x145cdf3a0` |
| removePlayerFromBannedList | `0x001f` | `0x141621840` | `0x145cdfa80` {gameId, blazeId} |
| getBannedList | `0x0021` | `0x1416111a0` | request `0x145cdfad0`, reply `0x145cdfb20` |
| ejectHost | `0x0028` | `0x14116a9a0` | EjectHostRequest `0x145cdf120` {gameId, replaceHost} |
| updateAdminList | `0x006e` | `0x141161a30` | `0x145cdfcc0` {gameId, adminPlayerId} |

**kickPlayer in detail**, since it is the one fully decompiled:

```
Game::kickPlayer(Game* this, JobId* out, Player*, callback[4],
                 bool ban, u16 titleContext, const char* titleContextString,
                 int reason)
  this+0x08  = gameId
  this+0x7b8 = GameManagerAPI*
  reason     = 9, 0xa, 0xb, 0xc, 0xd, 0xe depending on ban flag and reason
  errors     0x650004 not in game, 0x6b0004 already leaving
```

It emits command `0x16` instead of `0x0b` when the target has a connection
group, which removes the whole party.

**Server issued only.** `swapPlayers`, `changeGameTeamId` and
`setDedicatedServerAttributes` are never sent by the client, so they are ours
to issue from the backend. Descriptor region `0x145ce0210`.

## D. BlazeServiceImpl queries, dispatch table `0x1448e5710`

| name | address | arguments |
| --- | --- | --- |
| fetchPlayerListByGameId | `0x14160ccd0` | `(this, outFuture, ctx, gameId)` |
| submitTrustedEndGameReport | `0x14161f3e0` | `(this, outFuture, ctx, report)` |
| fetchPlayerIdentityDatasByPersonaIds | `0x14160b830` | id list, feeds kick and ban |
| fetchPlayerIdentityDatasByExternalIds | `0x14160b550` | platform ids |
| fetchPlayerIdentityDatasByNucleusIds | `0x14160d270` | nucleus ids |

`BlazeServiceImpl + 0x18` holds a `GameManagerAPI*`, which is the practical way
to reach the Blaze objects.

## E. CommunityGames gRPC stubs

All unary, `(this, unique_ptr<Request>*, context, callback)`.

| method | address | use |
| --- | --- | --- |
| sendAdminCommand | `0x143b35150` | the wire call every admin command rides |
| controlServerLifecycle | `0x143b23df0` | start, stop, keep alive |
| banPlayer | `0x143b23a20` | backend ban |
| revokePlayerBan | `0x143b34d80` | backend unban |
| listBannedPlayers | `0x143b323f0` | ban list |
| getDetailedServerInfoV2 | `0x143b25b40` | source of the blob `0x1416c0d10` parses |
| getFilteredGameServers | `0x143b25f10` | server listing |
| updatePlayground | `0x143b36ea0` | the only map rotation writer: `MapRotation {repeated MapEntry maps, int rotationBehavior, int roundBehavior}` |
| setFollowableHost | `0x143b35520` | host discoverability |

## F. The adminserver wire schema

`AdminCommandType`, tag at `+0x70`, value at `+0x78`:

```
1 serverLifeCycleCommand    printer 0x143adfbc5
2 kickCommand               printer 0x143adfc8a
3 banCommand                printer 0x143adfd4f   {player @0x70, reason @0x80}
4 gameSessionControlCommand printer 0x143adfe14
5 unbanCommand              printer 0x143adfed9

ServerLifeCycleCommand     0x143ade530   1 shutDownEOR    2 shutDownNow
GameSessionControlCommand  0x143add730   1 restartRound   2 startNextRound
                                         3 startNextLevel
AdminCommandResultType     0x143ae1625   1 successResult  2 errorResult
```

Those eight leaf commands map one to one onto the eight queued controller
methods in section A.

## G. Server authoritative state modules

| name | owner | address |
| --- | --- | --- |
| updateQuestsProgress | ServerQuestModuleDataProviderOnlineImpl | `0x141b14f30` |
| questComplete | same | `0x141b14c40` |
| preparePlayerData | ServerQuestModuleImpl | `0x141b1ecf0` |
| updateRankExperience | ServerRankModuleDataProviderOnlineImpl | `0x141b22e40` |
| getRankStatus | same | `0x141b227d0` |
| reportCategoryStatsForCurrentRound | ServerStatModuleDataProviderOnlineImpl | `0x141b35f80` |
| getStats | same | `0x141b354a0` |
| getXpModifiers | ServerXpModifierModuleImpl | `0x141b4f350` |
| recordMeleeKill | ServerDogTagModuleDataProviderOnlineImpl | `0x141b01d20` |
| getPlayerCardLoadout | ServerInventoryModuleDataProviderOnlineImpl | `0x141af4ff0` |

The stat report carries category GUID
`{0xf25e5c6d, 0xb15332fc, 0x53a515fa, 0x731ea1f6, 0x6f0954c3}`, read through
`this+0x18` vtable `+0x38`.

## H. GameBrowsingControllerImpl, vtable region `0x1448ec7d0`

| name | address | slot |
| --- | --- | --- |
| search | `0x141933db0` | `0x1448ec808` |
| joinGame | `0x14192ada0` | `0x1448ec818`, message id `0x14822` |

`joinGame` acts on the local player, so it is match entry rather than server
control.

## I. Engine level and shutdown primitives

| name | address | signature |
| --- | --- | --- |
| broadcastLoadLevel | `0x1425733b0` | `(levelSetup*, char announce, byte flag)` |
| onControlMessage | `0x14256f4f0` | `(ServerManager*, Message*)`, switches on `*(int*)(msg+0xc)` |
| requestShutdown | `0x142574310` | `(ServerManager*, char immediate) -> bool` |

`broadcastLoadLevel` allocates a `0x60` byte ServerLoadLevelMessage (vtable
`0x144df75d0`), copies the level setup to `+0x30`, sets `+0x5c` to the flag and
inserts it into the queue at `[DAT_145f22058]+0x18`. That is how a rotation
entry is applied. With `announce` set it also logs through
`[DAT_145f22058]+0xb0`.

`requestShutdown` logs `Server shutdown`, sets `this+0xe2` to 1, `this+0xe0` to
the immediate flag, `*(this+0xc0)+0x3924` to its inverse, and `this+0xc9` or
`this+0xe1`. It sets flags and the tick performs the teardown.

## J. Notifications a preservation server emits

Dispatcher `0x1411f0fe0`, component `0x0004`. The client acts on these, so they
are how a command visibly lands.

```
0x0010 NotifyGameRemoved                  0x0064 NotifyGameStateChange
0x003c NotifyHostMigrationFinished        0x006e NotifyGameSettingsChange
0x0046 NotifyHostMigrationStart           0x0070 NotifyGameReset
0x0047 NotifyPlatformHostInitialized      0x0075 NotifyGamePlayerTeamRoleSlotChange
0x0050 NotifyGameAttribChange             0x0076 NotifyGameTeamIdChange
0x0051 NotifyDedicatedServerAttribChange  0x0077 NotifyProcessQueue
0x005a NotifyPlayerAttribChange           0x0078 NotifyPresenceModeChanged
0x005f NotifyPlayerCustomDataChange       0x0079 NotifyQueueChanged
0x007b NotifyGameModRegisterChanged       0x007c NotifyGameEntryCriteriaChanged
0x0087 NotifyHostedConnectivityAvailable  0x00ca NotifyAdminListChange
0x00e6 NotifyGameNameChange
```

## Finding the objects at runtime

AdminCommandsControllerImpl, chain verified end to end:

```
[0x145bdd6b0]                 OnlineRoot, vtable 0x1447b0b48, size 0x818
    +0x7b8 -> ControllerHost, vtable 0x1447f4b20, size 0xf20
        +0x08 -> ControllerContainer, vtable 0x1447f4ba0, size 0x90
            +0x30 -> AdminCommandsControllerImpl, vtable 0x1448eaa30
```

The constructor `0x140ac57f0` writes the global as its first act, so it is
authoritative. The graph only exists when
`*(u8*)(DAT_145bd1dc0 + 0x110)` is non zero and `DAT_145bc2c00` differs from 1,
checked in `FUN_140a44470`. Otherwise a `0x90` byte stub is installed and the
admin controller is absent. The config key is `ClientOnlineEnabled` at
`0x1447b0c48`.

To confirm a candidate object: `+0x30f` is `0x0f` (the SSO capacity byte of the
serverId at `+0x300`), `+0x364` holds a plausible currentMapIndex, `+0x3b0` is
a bool, and there are eight queue headers at `+0x80` through `+0x2b0`.

Other objects:

- CommunityGamesControllerImpl: scan for vtable `0x1448eaf38`. Container slot
  unknown. Fields: `+0x88` server list, `+0x428` and `+0x478` queues.
- GameBrowsingControllerImpl: scan for vtable `0x1448ec7d0`.
- Blaze objects: derive them. `Game+0x08` is the gameId, `Game+0x7b8` is the
  GameManagerAPI, `GameManagerAPI+0x70` is the component proxy holding the
  connection and the component id `0x0004`, and `GameManagerAPI+0x08` is the
  job owner whose `+0xbd0` is the job list. Use
  `thunk_FUN_14a7d3380(api, gameId) -> Game*` then
  `thunk_FUN_14a7e9ce0(game, blazeId) -> Player*`. A `GameManagerAPI*` sits at
  `BlazeServiceImpl + 0x18`.
- ServerManager: `DAT_145f22058` gives the queue at `+0x18`, the log sink at
  `+0xb0`, and an object at `+0xd0` whose `+0x110` is the level setup.
  A global for the `ServerManager*` itself stayed hidden.
- The client instance at `0x145f3e4d8` has no path to the online controller
  graph. The engine graph and the online graph are separate.
- The gRPC stub is injected, so it should be reached through a controller
  rather than constructed.

## Threading

Safe from a foreign thread:

- All eight queued AdminCommandsControllerImpl methods. Each builds a heap
  closure and submits through `FUN_1416c9cf0`, which takes the queue critical
  section (`DAT_1446653b8`) and releases it on both paths. Pass a non empty
  serverId to avoid the unlocked read and the error publish.
- `isLocalPlayerServerOwner` and `isServerOwner`, which only read.
- `broadcastLoadLevel`, whose queue insert is lock wrapped. Pass `announce = 0`
  to skip the logging call.
- The gRPC stubs, which are ordinary unary calls on a completion queue.

Needs the game thread:

- Every GameManagerComponent entry in section C, including kickPlayer. The
  Blaze SDK is single threaded and idle pumped, and the job list at
  `(*(GameManagerAPI+8))+0xbd0` carries no lock.
- `0x1416bb120`, which reads the live Blaze attribute map.
- `0x1416ba6a0` and `0x1416c0d10`, which mutate controller fields with no lock.
- `ServerManager::onControlMessage` and `requestShutdown`.
- Everything in section G, whose locking stayed unverified.
- Section J handlers are inbound only and should never be called.

## Known gaps

1. The polarity of `0x1416c7e80` against `0x1416c8240` for shutDownEOR versus
   shutDownNow. The pairing is solid, the two differ only by a bool the op sets
   to 1 or 0, so confirm at runtime.
2. The container slots for BlazeServiceImpl, CommunityGamesControllerImpl and
   GameBrowsingControllerImpl. Only AdminCommandsControllerImpl is pinned.
3. Nine CommunityGamesControllerImpl vtable slots are cached state getters that
   stayed unnamed, and two (`+0x18`, `+0x48`) are absent from the database as
   functions.
4. `ServerManager`'s instance pointer.
5. The message ids come from the sweeps and were left unverified afterwards.
6. `0x1416c1aa0` and `0x1416beeb0`, two more handlers the admin controller
   registers, were left unchased.
