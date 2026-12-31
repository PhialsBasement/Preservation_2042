/* Native IClientRankService::createService. Run on the game thread after
 * EADP initialization. The factory consumes its input shared pointers;
 * retain the returned native shared pointer for this process's lifetime. */
typedef void *(__attribute__((ms_abi)) *HeadlessRpcHubFn)(uint64_t, uint64_t *);
typedef void *(__attribute__((ms_abi)) *HeadlessRpcFactoryFn)(
    uint64_t *, uint64_t *, uint64_t *);
typedef struct {
    int (*read)(uint64_t, void *, size_t);
    HeadlessRpcHubFn hub;
    HeadlessRpcFactoryFn create;
} HeadlessRpcServiceOps;

static uint64_t g_headlessRankService[2];
static uint64_t g_headlessRankOwner, g_headlessRankHub;
static int g_headlessRankAttempted, g_headlessRankLogged;

static int HeadlessRpcReadAt(const HeadlessRpcServiceOps *ops, uint64_t base,
                             size_t offset, void *out, size_t size) {
    return base && offset <= UINTPTR_MAX - base &&
           size <= UINTPTR_MAX - (base + offset) &&
           ops->read(base + offset, out, size);
}

static int HeadlessRpcControl(const HeadlessRpcServiceOps *ops, uint64_t ctrl,
                              uint64_t expected_vt) {
    uint64_t vt, methods[3];
    uint32_t refs[2];
    return HeadlessRpcReadAt(ops, ctrl, 0, &vt, 8) &&
           (!expected_vt || vt == ImgAddr(expected_vt)) &&
           HeadlessRpcReadAt(ops, vt, 0, methods, sizeof methods) &&
           methods[1] && methods[2] &&
           HeadlessRpcReadAt(ops, ctrl, 8, refs, sizeof refs) &&
           refs[0] && refs[0] <= INT32_MAX && refs[1] && refs[1] <= INT32_MAX;
}

static uint64_t HeadlessRpcServiceBlocked(const char *reason) {
    if (!g_headlessRankLogged) {
        g_headlessRankLogged = 1;
        PLog("rpc: native headless service blocked: %s", reason);
    }
    return 0;
}

static int HeadlessRpcServiceValid(const HeadlessRpcServiceOps *ops, uint64_t hub) {
    uint64_t fields[4], net_vt;
    return HeadlessRpcReadAt(ops, g_headlessRankService[0], 0, fields, sizeof fields) &&
           fields[0] == ImgAddr(0x4f9a7d0) && fields[1] == hub &&
           HeadlessRpcControl(ops, g_headlessRankService[1], 0x49f6558) &&
           HeadlessRpcReadAt(ops, fields[2], 0, &net_vt, 8) && net_vt &&
           HeadlessRpcControl(ops, fields[3], 0);
}

static uint64_t HeadlessRpcServiceWithOps(uint64_t service,
                                         const HeadlessRpcServiceOps *ops) {
    uint64_t vt, pair[2], hub_vt, getter;
    if (!ops || !ops->read || !ops->hub || !ops->create)
        return HeadlessRpcServiceBlocked("missing native operations");
    if (!HeadlessRpcReadAt(ops, service, 0, &vt, 8) || vt != ImgAddr(0x48e6038) ||
        !HeadlessRpcReadAt(ops, vt, 0x28, &getter, 8) || getter != ImgAddr(0xc71800) ||
        !HeadlessRpcReadAt(ops, service, 0x18, pair, sizeof pair) ||
        !HeadlessRpcReadAt(ops, pair[0], 0, &hub_vt, 8) || hub_vt != ImgAddr(0x49ef910) ||
        !HeadlessRpcControl(ops, pair[1], 0))
        return HeadlessRpcServiceBlocked("EADP Hub is not ready");
    if (g_headlessRankAttempted) {
        if (g_headlessRankOwner != service || g_headlessRankHub != pair[0] ||
            !HeadlessRpcServiceValid(ops, pair[0]))
            return HeadlessRpcServiceBlocked("owner changed or native service is incomplete");
        return g_headlessRankService[0];
    }
    static const uint8_t thunk[] = {0xe9, 0x1b, 0xac, 0x46, 0x0e};
    static const uint8_t factory[] = {0x40,0x53,0x56,0x57,0x48,0x81,0xec,0x80,0,0,0};
    static const uint8_t ctor[] = {
        0x48,0x89,0x5c,0x24,0x10,0x48,0x89,0x6c,0x24,0x18,
        0x56,0x57,0x41,0x54,0x41,0x56,0x41,0x57,
        0x48,0x83,0xec,0x50,0x33,0xff,
        0x48,0x8d,0x05,0x31,0x44,0x4e,0x01,0x48,0x89,0x01,
    };
    uint8_t bytes[sizeof ctor];
    if (!ops->read(ImgAddr(0x3ab8050), bytes, sizeof thunk) || memcmp(bytes, thunk, sizeof thunk) ||
        !ops->read(ImgAddr(0x11f22c70), bytes, sizeof factory) || memcmp(bytes, factory, sizeof factory) ||
        !ops->read(ImgAddr(0x3ab6380), bytes, sizeof ctor) || memcmp(bytes, ctor, sizeof ctor))
        return HeadlessRpcServiceBlocked("native factory or constructor bytes differ");

    uint64_t owned_hub[2] = {0, 0}, empty_handler[2] = {0, 0};
    g_headlessRankAttempted = 1;
    g_headlessRankOwner = service;
    g_headlessRankHub = pair[0];
    ops->hub(service, owned_hub);
    if (owned_hub[0] != pair[0] || owned_hub[1] != pair[1])
        return HeadlessRpcServiceBlocked("native Hub getter changed its owner");
    /* Both temporaries are consumed, even if allocation fails. Do not
     * release them again, or manufacture a shared pointer from raw fields. */
    ops->create(g_headlessRankService, owned_hub, empty_handler);
    if (!HeadlessRpcServiceValid(ops, pair[0]))
        return HeadlessRpcServiceBlocked("native Rank service construction failed");
    PLog("rpc: native headless Rank service %p hub %p",
         (void *)g_headlessRankService[0], (void *)pair[0]);
    return g_headlessRankService[0];
}

static uint64_t HeadlessRpcService(uint64_t service) {
    const HeadlessRpcServiceOps ops = {
        DsReadNative,
        (HeadlessRpcHubFn)ImgAddr(0xc71800),
        (HeadlessRpcFactoryFn)ImgAddr(0x3ab8050),
    };
    return HeadlessRpcServiceWithOps(service, &ops);
}
