/* Native transport bootstrap only. The caller must run on the game thread
 * after TrustedLogin and supply the dedicated server's fetched configuration.
 * Player authentication and ClientContext construction belong to other paths.
 */
typedef struct {
    const char *data;
    uint64_t length;
} EadpHeadlessView;

typedef struct {
    uint32_t timeout_seconds, maximum_response_size, connections;
} EadpHeadlessOptions;

typedef int (__attribute__((ms_abi)) *EadpHeadlessEnvironmentFn)(void);
typedef void (__attribute__((ms_abi)) *EadpHeadlessHubInitFn)(
    uint64_t, int, const EadpHeadlessView *, const EadpHeadlessView *,
    const EadpHeadlessView *);
typedef void (__attribute__((ms_abi)) *EadpHeadlessGatewayInitFn)(
    uint64_t, const EadpHeadlessView *, const EadpHeadlessView *,
    const EadpHeadlessOptions *);

typedef struct {
    int (*read)(uint64_t, void *, size_t);
    EadpHeadlessEnvironmentFn environment;
    EadpHeadlessHubInitFn hub_init;
    EadpHeadlessGatewayInitFn gateway_init;
} EadpHeadlessOps;

typedef struct {
    uint64_t owner, gateway, service, provider;
    int attempted_hub, attempted_gateway, failed, logged, ready;
} EadpHeadlessAttempt;

/* One transport owner per process. Never retry a failed native initializer. */
static EadpHeadlessAttempt g_eadpHeadlessAttempt;
static int g_eadpHeadlessUntrackedLogged;

static int EadpHeadlessRead(uint64_t address, void *out, size_t size) {
    return address && size <= UINTPTR_MAX - address &&
           DsReadNative(address, out, size);
}

static int EadpHeadlessReadAt(const EadpHeadlessOps *ops, uint64_t object,
                            size_t offset, void *out, size_t size) {
    return object && offset <= UINTPTR_MAX - object &&
           ops->read(object + offset, out, size);
}

static int EadpHeadlessVtable(const EadpHeadlessOps *ops, uint64_t object,
                            uint64_t expected) {
    uint64_t vt;
    return EadpHeadlessReadAt(ops, object, 0, &vt, sizeof vt) &&
           vt == ImgAddr(expected);
}

static int EadpHeadlessShared(const EadpHeadlessOps *ops, uint64_t object,
                            uint64_t control) {
    uint64_t vt, methods[3];
    uint32_t counts[2];
    return object && EadpHeadlessReadAt(ops, object, 0, &vt, sizeof vt) && vt &&
           EadpHeadlessReadAt(ops, control, 0, &vt, sizeof vt) &&
           EadpHeadlessReadAt(ops, vt, 0, methods, sizeof methods) &&
           methods[1] && methods[2] &&
           EadpHeadlessReadAt(ops, control, 8, counts, sizeof counts) &&
           counts[0] && counts[0] <= INT32_MAX &&
           counts[1] && counts[1] <= INT32_MAX;
}

static int EadpHeadlessHub(const EadpHeadlessOps *ops, uint64_t service,
                         uint64_t *hub) {
    uint64_t pair[2], persistence[2];
    if (!EadpHeadlessReadAt(ops, service, 0x18, pair, sizeof pair) ||
        !EadpHeadlessReadAt(ops, service, 0x38, persistence, sizeof persistence))
        return -1;
    *hub = pair[0];
    if (!pair[0])
        return (!pair[1] && !persistence[0] && !persistence[1]) ? 0 : -1;
    /* Persistence's payload has no vtable; validate its shared control. */
    uint64_t persist_vt;
    uint32_t counts[2];
    return EadpHeadlessVtable(ops, pair[0], 0x49ef910) &&
           EadpHeadlessShared(ops, pair[0], pair[1]) && persistence[0] &&
           EadpHeadlessReadAt(ops, persistence[1], 0, &persist_vt, sizeof persist_vt) &&
           persist_vt == ImgAddr(0x48e51f0) &&
           EadpHeadlessReadAt(ops, persistence[1], 8, counts, sizeof counts) &&
           counts[0] && counts[0] <= INT32_MAX && counts[1] &&
           counts[1] <= INT32_MAX ? 1 : -1;
}

/* Returns a connection count, or -1 for an inconsistent/unreadable vector. */
static int EadpHeadlessConnections(const EadpHeadlessOps *ops,
                                 uint64_t provider, uint32_t limit) {
    uint64_t vector[3];
    if (!EadpHeadlessReadAt(ops, provider, 0x140, vector, sizeof vector) ||
        vector[1] < vector[0] || vector[2] < vector[1] ||
        ((vector[1] - vector[0]) & 15) || ((vector[2] - vector[0]) & 15) ||
        (!vector[0] && (vector[1] || vector[2]))) return -1;
    uint64_t count = (vector[1] - vector[0]) / 16;
    if (count > limit) return -1;
    for (uint64_t i = 0; i < count; i++) {
        uint64_t pair[2];
        if (!EadpHeadlessReadAt(ops, vector[0], (size_t)i * 16, pair, sizeof pair) ||
            !EadpHeadlessShared(ops, pair[0], pair[1])) return -1;
    }
    return (int)count;
}

static int EadpHeadlessFail(EadpHeadlessAttempt *attempt, const char *reason) {
    int *logged = attempt ? &attempt->logged : &g_eadpHeadlessUntrackedLogged;
    if (attempt) attempt->failed = 1;
    if (!*logged) {
        *logged = 1;
        PLog("eadp: headless transport initialization blocked: %s", reason);
    }
    return 0;
}

static int EadpHeadlessInitializeWithOps(uint64_t owner, const char *client_id,
        const char *url, const char *tenancy, uint32_t timeout_seconds,
        uint32_t maximum_response_size, uint32_t connections,
        const EadpHeadlessOps *ops) {
    uint64_t gateway, service, provider, linked_service, hub, allocator;
    uint64_t hub_init, gateway_init;
    EadpHeadlessAttempt *attempt = &g_eadpHeadlessAttempt;
    if (!ops || !ops->read || !ops->environment || !ops->hub_init ||
        !ops->gateway_init || !client_id || !*client_id || !url || !*url ||
        !tenancy || !*tenancy || !timeout_seconds || !maximum_response_size ||
        !connections || connections > 64)
        return EadpHeadlessFail(NULL, "invalid configuration or native operations");
    if (!EadpHeadlessVtable(ops, owner, 0x48ea7a0) ||
        !EadpHeadlessReadAt(ops, owner, 0x98, &gateway, sizeof gateway) ||
        !EadpHeadlessReadAt(ops, owner, 0xa0, &service, sizeof service) ||
        !EadpHeadlessVtable(ops, gateway, 0x48eda78) ||
        !EadpHeadlessVtable(ops, service, 0x48e6038) ||
        !EadpHeadlessReadAt(ops, gateway, 0x30, &linked_service, sizeof linked_service) ||
        linked_service != service ||
        !EadpHeadlessReadAt(ops, gateway, 0x38, &provider, sizeof provider) ||
        !EadpHeadlessVtable(ops, provider, 0x48ebcd8) ||
        !EadpHeadlessReadAt(ops, provider, 0x10, &linked_service, sizeof linked_service) ||
        linked_service != service ||
        !EadpHeadlessReadAt(ops, service, 8, &allocator, sizeof allocator) || !allocator ||
        !EadpHeadlessReadAt(ops, allocator, 0, &linked_service, sizeof linked_service) ||
        !linked_service ||
        !ops->read(ImgAddr(0x48e6040), &hub_init, sizeof hub_init) ||
        hub_init != ImgAddr(0x1636730) ||
        !ops->read(ImgAddr(0x48eda80), &gateway_init, sizeof gateway_init) ||
        gateway_init != ImgAddr(0x1927740))
        return EadpHeadlessFail(NULL, "native object graph or initializer slot mismatch");

    if (!attempt->service) {
        attempt->owner = owner;
        attempt->gateway = gateway;
        attempt->service = service;
        attempt->provider = provider;
    }
    if (attempt->failed) return 0;
    if (attempt->owner != owner || attempt->gateway != gateway ||
        attempt->service != service || attempt->provider != provider)
        return EadpHeadlessFail(attempt, "service ownership changed");

    int hub_state = EadpHeadlessHub(ops, service, &hub);
    int count = EadpHeadlessConnections(ops, provider, connections);
    if (hub_state < 0 || count < 0 || (!hub_state && count))
        return EadpHeadlessFail(attempt, "inconsistent Hub or connection state");
    if (!hub_state) {
        if (attempt->attempted_hub || attempt->ready)
            return EadpHeadlessFail(attempt, "Hub disappeared after initialization");
        EadpHeadlessView id = {client_id, strlen(client_id)}, empty = {NULL, 0};
        int environment = ops->environment();
        if (environment < 0 || environment > 3)
            return EadpHeadlessFail(attempt, "invalid native environment");
        attempt->attempted_hub = 1;
        ops->hub_init(service, environment, &id, &empty, &empty);
        if (EadpHeadlessHub(ops, service, &hub) != 1)
            return EadpHeadlessFail(attempt, "native Hub initialization was incomplete");
        count = EadpHeadlessConnections(ops, provider, connections);
        if (count < 0)
            return EadpHeadlessFail(attempt, "connections changed inconsistently during Hub initialization");
    }
    if (!count) {
        if (attempt->attempted_gateway || attempt->ready)
            return EadpHeadlessFail(attempt, "connections disappeared after initialization");
        EadpHeadlessView endpoint = {url, strlen(url)}, tenant = {tenancy, strlen(tenancy)};
        EadpHeadlessOptions options = {timeout_seconds, maximum_response_size, connections};
        attempt->attempted_gateway = 1;
        ops->gateway_init(gateway, &endpoint, &tenant, &options);
        count = EadpHeadlessConnections(ops, provider, connections);
        if (count != (int)connections || EadpHeadlessHub(ops, service, &hub) != 1)
            return EadpHeadlessFail(attempt, "native gateway initialization was incomplete");
    }
    g_eadpSvc = service;
    if (!attempt->ready) {
        attempt->ready = 1;
        PLog("eadp: native headless transport ready: service %p hub %p connections %d",
             (void *)service, (void *)hub, count);
    }
    return 1;
}

static int EadpHeadlessInitialize(uint64_t owner, const char *client_id,
        const char *url, const char *tenancy, uint32_t timeout_seconds,
        uint32_t maximum_response_size, uint32_t connections) {
    const EadpHeadlessOps ops = {
        EadpHeadlessRead,
        (EadpHeadlessEnvironmentFn)ImgAddr(0x16e2e60),
        (EadpHeadlessHubInitFn)ImgAddr(0x1636730),
        (EadpHeadlessGatewayInitFn)ImgAddr(0x1927740),
    };
    return EadpHeadlessInitializeWithOps(owner, client_id, url, tenancy,
        timeout_seconds, maximum_response_size, connections, &ops);
}
