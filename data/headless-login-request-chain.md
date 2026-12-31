# Native client login request: established boundary

Static follow-up, 2026-09-18. Absolute VAs, image base `0x140000000`. No source or runtime changes. Ghidra function `0x1416b5290` was defined after verifying its real prologue, preceding function return at `0x1416b528f`, and vtable entry. Its internal unwind fragment starting `0x1416b52c8` is not the function entry.

## Finding

The constructed client online services expose a concrete native connect operation. The current headless run has not advanced through its connect sequence. This is an upstream request/sequence-start problem, not evidence of a login attempt rejected by Blaze. The original UI/entity caller of the virtual connect operation remains unidentified; this trace does not prove that an omitted UI entity was its sole producer.

## Ownership and request chain

`0x140ac5a10` constructs the client service bundle owned at OnlineRoot `+0x7b0`:

- Bundle `+0x70`: `OnlineExtensionServiceImpl`, allocated `0x270` bytes by `0x1415e5480 -> 0x14bf353e0`, constructor `0x1415dda30`, primary vtable `0x1448e4f20`. Its scheduler registration uses literal `OnlineExtensionServiceImpl_update` at `0x1448e4fc8`.
- Bundle `+0x108`: `ClientSessionModuleImpl`, allocated `0x300` through `0x14c032d40 -> 0x141675dd0 -> 0x141680510`, primary vtable `0x1448ea640`. Constructor stores the extension above at session `+0x78`. Its scheduler registration names `ClientSessionModuleImpl_update` at `0x1448ea700`.

These constructors belong to OnlineRoot's service setup, not BFUISystem construction. The parent agent confirmed both objects exist in the headless run.

One more upstream layer is concretely resolved. Root `+0x7b8` owns a facade constructed by `0x140d2d900`; its `+8` points to the service-wrapper object constructed by `0x140d2dbb0`. Wrapper `+8` is the `0x140`-byte connection controller constructed through `0x14923e660 -> 0x14c032350 -> 0x14167fe30`, vtable `0x1448eacd0`. Controller `+0x10` holds ClientSessionModuleImpl. Controller virtual `+8 = 0x1416b4b60` sets its own state `+0x98 = 2` and immediately calls the session's virtual `+8`, beginning the chain below. The constructor's default controller state is one.

Root setup `0x140ac3740` also publishes this controller at global `0x145bdea50`; its registered teardown callback `0x140ad0c60` clears the global. The searched PE references did not reveal a reader that requests a connection.

```text
ClientSession virtual +0x08 = 0x1416b5290
  if session+0x150 == 3: return already-completed result
  otherwise:
    clear session+0x214 when set
    set session+0x150 = 2
    schedule via 0x1416c9cf0(session+0x100, ..., 0x1416a7f00, ...)
      0x1416a7f00 -> 0x141696ff0
        "ClientSessionModuleImpl::connectWithoutRetry"
        -> 0x1416b5b50: phase +0x188 = 2, build retry-delay/user/login sequence
          callback 0x1416a4db0 -> 0x1416788f0:
            phase +0x188 = 1
            extension virtual +0x30 requests/obtains the user
          callback 0x1416a7f20 -> 0x141678060:
            phase +0x188 = 3
            increment attempt count +0x1e8
            save user identity at +0x270
            extension virtual +0x08 = 0x1415e4c20
              -> 0x142a77890(onlineManager, 2, user, defaultIndex, 0)
```

The async callback steps execute on successful prior results; errors are propagated through their continuation objects. Later `0x14168e840` writes phase five. Do not directly call continuation functions without their expected result/closure objects.

`0x1415e4c20` first checks existing online/service readiness. When a new request is needed, it creates the continuation, locks extension `+0x70`, checks its request-started byte `+0xa8`, sets that byte to one, then calls mode-two `0x142a77890`. Helper `0x1415e2470` contains the same request, and success callback `0x1415e7760` is another mode-two path. These are not entity constructors.

The raw PE scan finds only the vtable pointer at `0x1448ea648` referring to native connect entry `0x1416b5290`; it does not reveal a direct call. This is expected for a virtual interface and leaves its upstream caller unresolved.

## Live distinction supplied by the parent agent

Current session object `0x4b869c20` has phase `+0x188 = 0`, attempt count `+0x1e8 = 0`, user identity `+0x270 = 0`. Its extension pointer at `+0x78` is `0x4b864600`, with request-started `+0xa8 = 0`. The lower Blaze controller `0x8ad0f00` remains state zero with empty user/request storage. See `headless-login-live-trace.md` for primary runtime observations.

This rules out the observed stall occurring after the native sequence reached the login-request step. Phase zero alone cannot distinguish a never-invoked virtual connect entry from a request stalled before its scheduled continuation. Session `+0x150`, the virtual entry, and its scheduled continuation are the next precise boundary to inspect.

Additional live reads supplied by the parent narrow this further: session `+0x150 = 1`, while the connect entry immediately sets it to two and only skips when it equals three. The upstream connection controller at `0x4b86add0` has vtable `0x1448eacd0`, points to the same session at `+0x10`, and its own `+0x98` remains the constructor default one. This is consistent with no request through that controller and rules out its session entry's already-connected skip gate. It is still a state snapshot rather than historical call tracing.

Heap references to that controller at `0x32835860`, `0x3288fe40`, `0x32891ca0`, and `0x328dc660` contain callbacks `0x1416c1ef0`, `0x1416c1f20`, `0x1416c1b40`, and `0x1416bef70`. All four match constructor-bound event subscribers in `0x14167fe30`; they do not establish an external connection requester.

## ClientOnlineEnabled is not a demonstrated config switch

OnlineRoot constructor `0x140ac57f0` passes `ClientOnlineEnabled` (`0x1447b0c48`) to `0x14bf28350` for its object at root `+0x790`. That constructor allocates a shared `0x1b0`-byte object with locks, task collections, and timer state; `0x140acf420` updates it through `0x1415ebde0(*(root+0x790), dt)`. Service constructors use its shared context to register updates.

The literal is therefore a scheduler/context name in the code traced here. It is not sufficient evidence of a boolean configuration variable that the UI must toggle. The task scheduler may still contain execution gates, but their semantics require their own trace.

## Limits

The existing proof that Enable=0 omits BFUISystem, and that early noconnect omits initial client replication, explains removal of possible request producers. It does not identify which producer normally invokes ClientSession `+0x08`. No named Online/Presence/Login entity was recovered from the searched PE string/type evidence. An exact UI/asset-graph causal statement remains unproven.

The next bounded way to identify that producer is a controlled normal-start trace of connection-controller entry `0x1416b4b60`, recording the caller and stack, with session entry `0x1416b5290` covering callers that bypass the controller. Compare the recovered caller with headless startup. No such normal-start experiment was performed by this subtask.
