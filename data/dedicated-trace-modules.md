# Native server versus client: module registration audit

2026-09-18. Static evidence from `bf2042_live_image.bin` and PE-mapped
`BF2042_unwrapped.exe`; addresses are image VAs, base `0x140000000`.

## Coverage and limits

App module enumerator `0x14035e3a0` passes the pair `{isServer,isDedicated}`
to the normal list `0x14035ac10`. A linear instruction walk identified
**290 factory calls to 235 unique direct targets**. Unconditional jump chains
were resolved and all 235 resulting bodies inspected. The retained
[factory evidence](dedicated-module-factory-audit.json) includes call sites,
jump chains and decompilations, including factories without mode-dependent
behavior. This is a factory-body audit, not a complete transitive audit of
every later virtual callback or global flag read.

There are 33 calls to the pure-null `0x14035a830` and 17 to pure-null
`0x1404fbb90`. Other factories may return null **after registering types,
callbacks, or settings**. A missing module object does not imply absence of
all subsystem initialization.

Eighteen factories actually consume the flag pair (including forwarding or
storage). `0x1488587c0` also has a decompiler parameter but uses it in
obfuscation-related pointer arithmetic; that alone is not a flag consumer.

## Flag-sensitive factories

`S` is the first byte, app.isServer; `D` is the second, app.isDedicated.
Labels below describe verified effects; unnamed modules are left unnamed.

| Factory -> resolved body | Client/server distinction |
| --- | --- |
| `140808460 -> 1489bcbb0` | Both: alloc0x18, vtable144773c68; stores S/D at +0x10/+0x11. No meaningful role-dependent behavior established from these stores alone. |
| `14080e450 -> 1489e8240` | S=0 only: registers four types and alloc0x10, vtable144774a08. S=1 returns null. |
| `1408889d0 -> 148d0db90` | Shared setup, then client audio module14477f178 or server module14477f018. Client init140889840 installs loaders; server init140889890 registers SerializedAudioPatch/SoundResource hashes. |
| `1408a09c0 -> 148d79100` | Shared setup, then client module144780318 or server module1447801d0. Server init1408a4680 registers NewWaveResource hashes. |
| `140a35bc0 -> 14906ee10` | S=0-only initializers140a48c90/140cde530 and callback140ce8010; shared settings/provider setup. Helper140a4a380(S) registers 24 client-only and 24 common providers. Alloc0x110, ctor140a2e330 stores S+0x70. |
| `140dca390 -> 149f60b30` | S=0 calls14a075a80/140ebff10/140f4c510/140fbda30. Other registration and module144810588 remain shared. This is the UI module; see renderer report for lifecycle and callback behavior. |
| `141b976a0 -> 14c28b4b0` | Shared setup plus141ba6c60(S): seven client-only provider registrations, seven common. Module144901cd8 remains on both paths. |
| `141d62a90 -> 14c9e5790` | Only S=0 AND D=0 performs registrations and returns module1449330c8. Either flag suppresses the body. |
| `1421415c0 -> 14d372c20` | S=0-only initialization/registration and alloc0x80, module144a15f88. |
| `142546920 -> 14e85e330` | Calls1425aef00(D), but that callee ignores its argument. Common server-settings setup, module144df4428 stores S+0x10; callback14254e7a0 (+0xb8) calls14257de80 only for S=0. |
| `142852580 -> 14f32f0c0` | Always returns null; S=0 writes callbacks145f80430..145f80448. Demonstrates side effects without a returned module. |
| `142ae2b40 -> 142ae29d0` | Both return module144e5ad58. S=0-only settings registration and142ae3ac0 initialization (contains EA Games literal). |
| `142b51bf0 -> 14f9915b0` | S=0-only ParamDbCs objects, global/subscriptions, module144e672d8. |
| `14307bbb0 -> 150868000` | S=0-only initialization and module144ed2e38. |
| `1431d4ba0 -> 150c9a600` | Both return module144eeacf8; stores S/D+0x18/+0x19. Callback1431d94d0 uses a separate phase descriptor; do not identify that descriptor byte as S without tracing its caller. |
| `1431f13b0 -> 150cf1740` | S=0-only module144eecc30; stores S/D+0x10/+0x11. Later callback1431ff760 forwards stored flags to150d06980; terrain-loader/hash registration also uses a separate phase descriptor. |
| `143353680 -> 15109e9f0` | S=0-only initialization14334c9d0, module144f096b8 and callback14334bae0. |
| `1434ddf60 -> 1434dded0 -> 151516cd0` | Shared callback1434a30b0; client module144f25c88 or server144f25e48. Client +0xa0 performs Enable-gated device setup; server +0xa0 is a no-op. Client/server resource init143535bf0/143535ad0 differs. |

Consequently, forcing only `GameRenderSettings.Enable=0` leaves the client
factory selections and client registration side effects in place. Native
`isServer` changes substantially more than one rendering byte. Conversely,
`-dedicated` alone is not equivalent to `isServer`.

## Resource-registration distinction

Server-specific audio and graphics module methods call `0x142e7e200` with
pairs of resource hashes. Graphics server init `0x143535ad0` includes
OccluderMesh, MeshResource, FluxMesh and Enlighten-related types.

`0x142e7e200` locks `0x1460999e0`, inserts both supplied 32-bit IDs into the
set at `0x14609a988`, and unlocks. It is distinct from loader registration
`0x142e7e270`. The inspected xrefs show writes but do not establish a
reader that skips asset loading. Calling these entries "skip aliases" or
claiming no graphics assets are read would exceed this evidence.

An additional resource module, factory `0x142c453a0 -> 0x14fce7bf0`, depends
on global `0x145feb130`, not a direct flag-pair read. Its vtable144e79fd0
slot+0x20=142c4d3e0 registers roughly 45 hash pairs. Global-mediated effects
like this are outside the direct flag-consumer count above.

Settings provider helper `0x140ee4ef0` obtains the provider's key through
vtable+8 and inserts `{key,provider}` into a sorted collection if absent.
The client/server provider branches above therefore change registration,
not merely the size of the returned module vector.

## Two corrections to previous notes

**Editor does have modules.** `0x14035e3a0` restores RCX=output vector and
RDX=pair before tail-jumping to `0x14035cbf0` for `-editor`. That alternate
enumerator has 37 factory invocations. Ghidra's earlier no-argument display
was misleading. The alternate list is real; no claim of a usable editor or
server follows from it.

**App+0x68 is not game+0x68.** App method `0x140360db0` registers callbacks
`0x140dc3970/0x140dc3990` and appends an object allocated by `0x1403aa220`
(size0x218, vtable144713d38, global14575ff20). Its size and creation slot do
not identify it as the renderer. Game method `0x140361090`, at game+0x68,
dispatches through the actual renderer global145f53c90. The old notes
conflated these different virtual receivers.

## Evidence quality

Ghidra can miss real functions and data xrefs. For example, it reported no
xrefs to142c4d3e0, while raw PE bytes contain the pointer at144e79ff0.
Missing xrefs and decompiler-inferred unused arguments are not sufficient
proof of dead code. Crucial branches and vtable identities were checked
against mapped PE instructions and pointer values.
