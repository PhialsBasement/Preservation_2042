/* The standalone process uses the same release configuration the private
 * Blaze backend serves. Transport/context creation stays in native code. */
static const char *HeadlessReleaseValue(const char *key) {
    for (size_t i = 0; i < sizeof HEADLESS_RELEASE_CONFIG /
                           sizeof HEADLESS_RELEASE_CONFIG[0]; i++)
        if (!strcmp(HEADLESS_RELEASE_CONFIG[i].key, key))
            return HEADLESS_RELEASE_CONFIG[i].value;
    return NULL;
}

static uint32_t HeadlessReleaseNumber(const char *key, uint32_t fallback) {
    const char *value = HeadlessReleaseValue(key);
    if (!value || !*value) return fallback;
    char *end;
    unsigned long result = strtoul(value, &end, 10);
    return *end || !result || result > UINT32_MAX ? fallback : (uint32_t)result;
}

static int EadpHeadlessStartup(void) {
    static DWORD last;
    static int ready, context_logged;
    if (ready) return 1;
    DWORD now = GetTickCount();
    if (now - last < 250) return 0;
    last = now;
    uint64_t owner = CfgFindOwner();
    if (!owner) return 0;
    if (!EadpHeadlessInitialize(owner,
            HeadlessReleaseValue("gatewayClientId"),
            HeadlessReleaseValue("clientGrpcUrl"),
            HeadlessReleaseValue("clientGrpcTenancy"),
            HeadlessReleaseNumber("gatewayUnaryRequestTimeoutSeconds", 20),
            0x80000, HeadlessReleaseNumber("clientGrpcConnectionCount", 1)))
        return 0;

    uint64_t gateway, lower;
    if (!DsReadNative(owner + 0x98, &gateway, sizeof gateway) ||
        !DsReadNative(gateway + 0x38, &lower, sizeof lower)) return 0;
    g_headlessRpcLower = lower;
    if (!CtxTake()) return 0;
    uint64_t context_hub, context_control, service_hub;
    memcpy(&context_hub, g_ctxLocal, sizeof context_hub);
    memcpy(&context_control, g_ctxLocal + 8, sizeof context_control);
    int valid = DsReadNative(g_eadpSvc + 0x18, &service_hub, sizeof service_hub) &&
                context_hub == service_hub && context_control;
    ((CtxDtorFn)ImgAddr(RVA_CTX_DTOR))(g_ctxLocal);
    if (!valid) return 0;
    if (!context_logged) {
        context_logged = 1;
        PLog("rpc: native headless ClientContext factory ready");
    }
    if (!HeadlessConfigSeed(owner)) return 0;
    g_rpcService = HeadlessRpcService(g_eadpSvc);
    if (!g_rpcService) return 0;
    ready = 1;
    PLog("rpc: headless transport, context and release config initialized");
    return 1;
}
