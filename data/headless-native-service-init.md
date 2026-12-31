# Native headless EADP initialization trace

Static evidence from the unpacked image and Ghidra, 2026-09-18. No runtime calls were made by this research agent.

## EADP Hub service

`ClientSessionModuleImpl` (vtable `0x1448ea640`) stores its EADP service at `+0xa0`. The service constructor `0x141626b80` installs vtable `0x1448e5ed8`, stores allocator at `+8`, scheduler/context at `+0x10`, and leaves Hub shared pointer `+0x18/+0x20` null. It registers `0x14163b5a0` as `EadpHubServiceImpl_update` immediately.

The native initializer is service slot `+8 = 0x141636470`:

```c
struct StringView { const char *data; uint64_t length; };
void initialize(void *service, int environment,
                const StringView *clientId,
                const StringView *optional4,
                const StringView *optional5);
```

The initializer constructs a HubConfig with the existing allocator and copies `clientId`, calls Hub factory thunk `0x141ec2bb0 -> 0x14cf1ef10`, and moves the resulting shared pointer into service `+0x18/+0x20`. It creates callback persistence at `+0x38/+0x40`, configures logging from DiceOnlineSettings, sets environment on Hub slot `+0x90`'s service, then publishes the service `+0x28` initialization event through `0x140a4ad40`. Optional parameters 4/5 are used only when both lengths are nonzero.

The registered update `0x14163b5a0` checks Hub `+0x18` and calls Hub virtual slots `+0x10`, then `+0x20`. Therefore creating the Hub activates an already registered pump; no renderer or UI pump is involved in this specific chain.

## Normal native caller and usable subset

`0x1416b0000(session, outFuture, configMap)` reads configuration using `0x1416ba020(configMap, session+0x18, key, default)`. Session-local overrides are checked first, then the supplied map. Required keys are:

- `clientGrpcUrl` (missing error `0x15baa`)
- `clientGrpcTenancy` (`0x15bab`)
- `gatewayClientId` (`0x15bac`)
- `titleNucleusRedirectUrl` (`0x15bad`)

At `0x1416b03bc`, it calls the Hub initializer with `gatewayClientId`, environment from `0x1416e2ba0()`, and **two `{NULL, 0}` optional views**. This exact five-argument Windows x64 call is independently verified in disassembly; the decompiler omits the fifth argument at the call site.

Immediately afterward it initializes gateway service `session+0x98` through slot `+8`, passing URL view, tenancy view, and three uint32 options. Native defaults are timeout 20 seconds, maximum response size `0x80000`, and connection count 1. Later code invokes gateway slot `+0x10` for the player authentication sequence. Consequently calling the whole `0x1416b0000` is not equivalent to initializing transport only.

The bounded headless initialization candidate is the Hub initializer followed by the native gateway initializer, using real configuration and existing services. The Hub initializer itself has no player-login or UI prerequisite in this inspected body. Guard against replacing an already initialized Hub: normal code assumes its lifecycle controls repeated initialization. Constructing a Hub alone does not prove gateway transport, RPC ClientContext, or authentication readiness.

## Gateway transport initialization

The existing `ClientGatewayModuleImpl` at session `+0x98` has vtable `0x1448ed8f8`. Its initializer slot `+8` is thunk `0x141927450 -> 0x14c0de070`, independently verified and created in Ghidra at the actual target prologue:

```c
struct GatewayOptions {
    uint32_t timeoutSeconds;
    uint32_t maximumResponseSize;
    uint32_t connectionCount;
};
void initializeGateway(void *gateway, const StringView *url,
                       const StringView *tenancy, const GatewayOptions *options);
```

The method loads lower transport/provider `[gateway+0x38]` (vtable `0x1448ebb78`) and calls its slot `+0x40` with tenancy, then slot `+0x78` with URL/options. This body contains no player login.

- Lower slot `+0x40 = 0x1418a8b40` copies tenancy into the native string at lower `+0xf0`.
- Lower slot `+0x78 = 0x1418a8b80` calls `0x1418a8c50(lower,url,connectionCount)` and stores timeout at `+0x138`, maximum response size at `+0x13c`.
- `0x1418a8c50` copies URL into lower `+0x120`, registers its service names (`+0x70..+0x78`) through EADP service `[lower+0x10]` slot `+0x10`, then obtains the EADP Hub through service slot `+0x28`. For each requested connection it gets Hub slot `+0x88`'s transport service and calls that service's slot `+0x28` to construct a connection. Shared connection pairs are appended to vector lower `+0x140..+0x148`, stride 16 bytes.
- Its context provider slot `+8 = 0x14189b550 -> 0x14c09a730` takes `(lower, outContext)`. It obtains the Hub from EADP service slot `+0x28` and calls `0x141ea2520(outContext, hubSharedPtr)`, then `0x141f14380(outContext, -1)`. The lifecycle agent traces the remaining metadata construction.

Structural checks after these initialization calls should include Hub nonnull, lower connection-vector count equal to the requested positive count, and nonnull connection objects. These checks establish construction, not successful RPC or network authentication. The initializer clears/rebuilds the connection vector; it should not be retried blindly after construction succeeds.

## Generated Rank service creation without heap discovery

The generic shim sender consumes only the generated service's Hub pointer `+8` and network-handler shared pointer `+0x10/+0x18`. The original `RpcFindService` searched for an already instantiated `ClientRankService` (vtable `0x144f9a6f0`). A headless boot can initialize transport without instantiating this lazily created generated service.

Its native factory is `0x143ab7d60 -> 0x151a28f70`, with signature:

```c
SharedPtr *createRankService(SharedPtr *out,
                             SharedPtr *hubByValue,
                             SharedPtr *networkHandlerByValue);
```

It allocates the native `0x40` shared-control block through the Hub allocator: control vtable `0x1449f63d8`, 32-byte service body at control `+0x10`, allocator at control `+0x30`. It invokes constructor `0x143ab6090(body, hubCopy, networkCopy)` and establishes the shared pointer through `0x1403bcb40`. Both factory input pairs are consumed, even when allocation fails. The returned pair owns the service.

The constructor installs Rank vtable, stores the raw Hub at body `+8`, and retains a network-handler shared pointer at `+0x10/+0x18`. If the provided handler is empty, it obtains Hub slot `+0x88` through `0x1411f6490` and calls that transport service's slot `+0x20` with the literal `client.rank` (`0x1448eb970`) and an empty view. Therefore an empty handler input requests native handler creation/lookup; it does not require a previously captured client Rank service.

EADP service slot `+0x28 = 0x140c717d0` supplies a fresh owning Hub pair, incrementing both control counters. Pass that fresh pair into the factory, not an unretained copy of service fields, and do not release it again after the consuming call. The helper in `dll/runtime/headless_rpc_service.inc` retains the factory's output pair for process lifetime, validates the output Rank/control vtables, Hub identity, and live network shared control, and refuses a second construction after failure. Focused synthetic tests in `dll/tests/verify_headless_rpc_service.py` passed; real RPC completion remains the runtime transport test.

## Initial startup-level shutdown acknowledgment

`0x142571920` is the exact native manager acknowledgment entry (`0x142571930` is inside an instruction). It optionally writes loader `[manager+0xe8]+0x152=1`, then writes both manager bytes `+0xe4/+0xe5=1`. `0x1425771b0` requires `e4` before destroying the old server level and `e5` before finishing shutdown.

Native creator slot `+0x90 = 0x14035d040 -> 0x14746bea0` calls this setter on creator `+0x100`, then invokes reverse-order module completion hooks `+0x178` and `+0xf0(event 0xbf0f9789)`. Creator tables are `0x14470db48` and `0x14470e350`.

The ordinary client unload function `0x14259adf0` calls creator `+0x90` at `0x14259b12a`, after client-level/resource cleanup. The no-client-level fast path in `0x142597030` checks `client+0xa0==0 && client+0x1a8==0`, invokes creator slots `+0x78/+0x80/+0x88/+0x90`, and sets client unload phase `+0x1a4=4`. This establishes a native precedent for acknowledging an absent local level. A parked headless client can omit that state path. Calling the manager setter acknowledges only the server dependency, whereas calling creator `+0x90` also replays module completion hooks.
