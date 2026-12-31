
/* the services side: FUN_1493D55C0 asks the services object
   directly, so the facade patch never reaches it. give it a
   real isOnline and a real X whose +0x38 is a directory
   context, so the ONLINE directory factory runs */
#define RVA_SVC_VT2    0x47bd5d0
#define RVA_SVC_FALSE  0x35ef90
#define RVA_SVC_NULL   0x35a830
#define GATE_SVC_ON    0x937b76e
/* the player online id generator: false here makes the game
   fabricate a random id instead of using the BlazeId */
#define GATE_SVC_ONID  0xa3ac62
#define GATE_SVC_X     0x937b77b
#define DIRCTX_STRIDE  0x2e0

static uint64_t g_svcX[16];
static uint64_t g_dirCtx[4], g_dirCtxVt[8];
static uint64_t g_svcSaved[2];
static int g_svcArmed;
static uint64_t g_svcOnHits, g_svcXHits, g_dirHits;

typedef char (__attribute__((ms_abi)) *SvcFalseFn)(void *);
typedef void *(__attribute__((ms_abi)) *SvcNullFn)(void *);

/* 14160E990 resolves a service out of a type keyed map and the
   service turns out to be the BlazeHub, since hub+0x798 is the
   UserManager. the server hub has no such map, so return it */
static void *__attribute__((ms_abi)) DirCtxGet(void *self) {
    g_dirHits++;
    return (void *)((uint64_t *)self)[1];
}

static char __attribute__((ms_abi)) SvcIsOnline2(void *self) {
    uint64_t ra = (uint64_t)__builtin_return_address(0);
    if (ra == (uint64_t)ImgAddr(GATE_SVC_ON) ||
        ra == (uint64_t)ImgAddr(GATE_SVC_ONID)) {
        g_svcOnHits++;
        return 1;
    }
    return ((SvcFalseFn)ImgAddr(RVA_SVC_FALSE))(self);
}

static void *__attribute__((ms_abi)) SvcGetX(void *self) {
    if ((uint64_t)__builtin_return_address(0) ==
        (uint64_t)ImgAddr(GATE_SVC_X)) {
        g_svcXHits++;
        return g_svcX;
    }
    return ((SvcNullFn)ImgAddr(RVA_SVC_NULL))(self);
}

/* the server hub has no context object of its own, so supply
   one whose vt[8] hands back the hub. hub+0x798 is the
   UserManager the joining players land in */
static void PersistArmServices(uint64_t hub) {
    uint64_t vt = (uint64_t)ImgAddr(RVA_SVC_VT2);
    DWORD old;
    if (!hub) return;
    if (!VirtualProtect((void *)vt, 0x90, PAGE_READWRITE, &old)) {
        PLog("persist: services VirtualProtect failed %lu",
             GetLastError());
        return;
    }
    memset(g_svcX, 0, sizeof g_svcX);
    memset(g_dirCtxVt, 0, sizeof g_dirCtxVt);
    g_dirCtxVt[1] = (uint64_t)&DirCtxGet;
    g_dirCtx[0] = (uint64_t)g_dirCtxVt;
    g_dirCtx[1] = hub;
    g_svcX[7] = (uint64_t)g_dirCtx;
    if (!g_svcArmed) {
        g_svcSaved[0] = *(uint64_t *)(vt + 0x08);
        g_svcSaved[1] = *(uint64_t *)(vt + 0x68);
    }
    *(uint64_t *)(vt + 0x08) = (uint64_t)&SvcIsOnline2;
    *(uint64_t *)(vt + 0x68) = (uint64_t)&SvcGetX;
    VirtualProtect((void *)vt, 0x90, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)vt, 0x90);
    g_svcArmed = 1;
    PLog("persist: services armed on hub %p, um %p", (void *)hub,
         (void *)(CanRead((void *)(hub + HUB_USERMGR), 8)
                  ? *(uint64_t *)(hub + HUB_USERMGR) : 0));
}

static void CmdSvcOnline2(Resp *r, const char *line) {
    char as[32] = {0};
    sscanf(line, "%*s %31s", as);
    uint64_t vt = (uint64_t)ImgAddr(RVA_SVC_VT2);
    DWORD old;

    if (strcmp(as, "info") == 0) {
        RAppend(r, "armed=%d online=%llu getx=%llu dirget=%llu\n",
                g_svcArmed, (unsigned long long)g_svcOnHits,
                (unsigned long long)g_svcXHits,
                (unsigned long long)g_dirHits);
        RAppend(r, "X %p  X+0x38 %p  ctx base %p\n", (void *)g_svcX,
                (void *)g_svcX[7], (void *)g_dirCtx[1]);
        return;
    }
    if (!VirtualProtect((void *)vt, 0x90, PAGE_READWRITE, &old)) {
        RAppend(r, "VirtualProtect failed %lu\n", GetLastError());
        return;
    }
    if (strcmp(as, "off") == 0) {
        if (g_svcArmed) {
            *(uint64_t *)(vt + 0x08) = g_svcSaved[0];
            *(uint64_t *)(vt + 0x68) = g_svcSaved[1];
            g_svcArmed = 0;
        }
        VirtualProtect((void *)vt, 0x90, old, &old);
        RAppend(r, "services vtable restored\n");
        return;
    }
    if (!as[0]) {
        VirtualProtect((void *)vt, 0x90, old, &old);
        RAppend(r, "usage: svconline2 <ctxbase> | off | info\n");
        return;
    }

    VirtualProtect((void *)vt, 0x90, old, &old);
    PersistArmServices(ParseHex(as));
    RAppend(r, "services %p: +8 gated online, +0x68 -> X %p\n",
            (void *)vt, (void *)g_svcX);
    RAppend(r, "X+0x38 = ctx %p, vt[8] returns hub %p, um %p\n",
            (void *)g_dirCtx, (void *)g_dirCtx[1],
            (void *)(g_dirCtx[1] ? *(uint64_t *)(g_dirCtx[1] + 0x798)
                                 : 0));
    RAppend(r, "gates: on %p onid %p getx %p. reload a level\n",
            (void *)ImgAddr(GATE_SVC_ON),
            (void *)ImgAddr(GATE_SVC_ONID),
            (void *)ImgAddr(GATE_SVC_X));
    PLog("svconline2 armed, ctx base %llx",
         (unsigned long long)g_dirCtx[1]);
}
