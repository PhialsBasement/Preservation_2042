/* ---- construct Online ----
   the retail build hands every persistence module its offline
   provider, because the services object answers isOnline with
   the engine's shared false and has no backend connection. we
   supply both: a connection we own, and a stub per service. */

#define RVA_SVC_VTABLE   0x47bd5d0
#define RVA_EMPTY_FUTURE 0x1b237e0
#define SVC_ISONLINE     0x08
#define SVC_CONN         0x68
#define SVC_IS_SERVER    0x180
#define VT_SLOT_28       5
#define VT_SLOT_38       7

static uint64_t g_onConnVt[16], g_onHolderVt[8], g_onStubVt[16];
static uint64_t g_onRetryVt[8], g_onRetry[1];
/* the wrapper reads conn at +0x28, +0x30, +0x58 and +0x78, so
   the connection has to be at least 0x80 bytes and every one of
   those has to be an object the modules can use */
static uint64_t g_onConn[16], g_onHolder[1], g_onStub[1];
static uint64_t g_onSavedOnline, g_onSavedConn;
static int g_onArmed, g_onBranchesOn;

/* the module constructor picks a provider per module on
   isOnline. these are those ten branches: forcing each to its
   offline side keeps the objects real while isOnline says true */
static const struct { uint32_t rva; uint8_t len; uint8_t bytes[6]; }
g_onBranch[] = {
    {0x1990b44, 1, {0xeb}},
    {0x1990d47, 1, {0xeb}},
    {0x1990ede, 1, {0xeb}},
    {0x1990ff8, 1, {0xeb}},
    {0x19910c4, 1, {0xeb}},
    {0x1991250, 1, {0xeb}},
    {0x19913b3, 6, {0xe9, 0xe3, 0x00, 0x00, 0x00, 0x90}},
    {0x1991703, 1, {0xeb}},
    {0x1991ab3, 1, {0xeb}},
    {0x1992152, 1, {0xeb}},
};
#define ON_BRANCHES ((int)(sizeof g_onBranch / sizeof g_onBranch[0]))
static uint8_t g_onBranchOrig[ON_BRANCHES][6];

static int OnBranches(int apply) {
    int done = 0;
    for (int i = 0; i < ON_BRANCHES; i++) {
        uint8_t *at = (uint8_t *)ImgAddr(g_onBranch[i].rva);
        int n = g_onBranch[i].len;
        DWORD old;
        if (!CanRead(at, n)) continue;
        if (!VirtualProtect(at, n, PAGE_EXECUTE_READWRITE, &old)) continue;
        if (apply) {
            memcpy(g_onBranchOrig[i], at, n);
            memcpy(at, g_onBranch[i].bytes, n);
        } else {
            memcpy(at, g_onBranchOrig[i], n);
        }
        VirtualProtect(at, n, old, &old);
        FlushInstructionCache(GetCurrentProcess(), at, n);
        done++;
    }
    return done;
}

/* the services class is shared by the client and the server
   persistence services. lying to both hangs the client, so both
   answers are conditional on the is-server byte at +0x180 */
static int OnIsServer(void *self) {
    return self && CanRead(self, SVC_IS_SERVER + 1) &&
           ((unsigned char *)self)[SVC_IS_SERVER] != 0;
}

static char __attribute__((ms_abi)) OnIsOnline(void *self) {
    return OnIsServer(self) ? 1 : 0;
}

static void *__attribute__((ms_abi)) OnGetConn(void *self) {
    return OnIsServer(self) ? (void *)g_onConn : NULL;
}

static void *__attribute__((ms_abi)) OnGetStub(void *self) {
    (void)self;
    return g_onStub;
}

static void *__attribute__((ms_abi)) OnNull(void *self) {
    (void)self;
    return NULL;
}

/* the provider asks for a retry policy before every call and
   releases it after, so an all zero one is enough */
static void *__attribute__((ms_abi))
OnRetry38(void *self, uint64_t *out, uint64_t a, uint64_t b, uint64_t c) {
    (void)self; (void)a; (void)b; (void)c;
    if (out) { out[0] = 0; out[1] = 0; }
    return out;
}

typedef void *(*EmptyFutureFn)(void *, void *);

/* a completed future with no result, built the way the
   offline provider builds one, so the caller can chain it */
static void *OnDone(void *self, void *out) {
    return ((EmptyFutureFn)ImgAddr(RVA_EMPTY_FUTURE))(self, out);
}

static void *__attribute__((ms_abi))
OnStub38(void *self, void *out, void *req, void *policy) {
    PLog("online stub +38: req=%p policy=%p", req, policy);
    return OnDone(self, out);
}

static void *__attribute__((ms_abi))
OnStub28(void *self, void *out, void *a3, void *a4, void *policy) {
    PLog("online stub +28: a3=%p a4=%p policy=%p", a3, a4, policy);
    return OnDone(self, out);
}

/* the persistence services ctor picks its backend connection
   from two config bytes. both are zero here, so it builds the
   class that never dials. this forces the dialing one */
#define RVA_SVC_DIAL 0xb82b2f
static const uint8_t SVC_DIAL_ON[6] =
    {0xe9, 0x92, 0x00, 0x00, 0x00, 0x90};
static const uint8_t SVC_DIAL_OFF[6] =
    {0x0f, 0x85, 0x91, 0x00, 0x00, 0x00};
static int g_svcDialOn;

static int SvcDial(int apply) {
    uint8_t *at = (uint8_t *)ImgAddr(RVA_SVC_DIAL);
    const uint8_t *want = apply ? SVC_DIAL_ON : SVC_DIAL_OFF;
    const uint8_t *have = apply ? SVC_DIAL_OFF : SVC_DIAL_ON;
    DWORD old;
    if (!CanRead(at, 6)) return 0;
    if (memcmp(at, have, 6) != 0) return -1;
    if (!VirtualProtect(at, 6, PAGE_EXECUTE_READWRITE, &old)) return 0;
    memcpy(at, want, 6);
    VirtualProtect(at, 6, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 6);
    return 1;
}

static void CmdSvcDial(Resp *r, const char *line) {
    char as[16] = {0};
    sscanf(line, "%*s %15s", as);
    int want = (strcmp(as, "off") != 0);
    if (want == g_svcDialOn) {
        RAppend(r, "already %s\n", want ? "on" : "off");
        return;
    }
    int rc = SvcDial(want);
    if (rc == 1) {
        g_svcDialOn = want;
        RAppend(r, "services ctor: dialing connection %s\n",
                want ? "forced" : "restored");
        RAppend(r, "reload a level to build it\n");
        PLog("svcdial %s", want ? "on" : "off");
    } else if (rc < 0) {
        RAppend(r, "bytes at %p are not what was expected\n",
                (void *)ImgAddr(RVA_SVC_DIAL));
    } else {
        RAppend(r, "patch failed %lu\n", GetLastError());
    }
}
