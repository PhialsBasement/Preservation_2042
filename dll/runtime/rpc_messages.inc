/* ---- building a real request message ----
   the server rank codecs were stripped, but GetRankStatusRequest
   survived because the client shares it. so the read request is
   constructed the way EA constructs it, with EA's constructor
   and EA's vtable, rather than faked with hand written bytes */
#define RVA_GRS_CTOR  0x3aad540
#define RVA_GRS_VT    0x4f9a110
#define GRS_SIZE      0xC8
#define GRS_PLAYERS   0x70
#define GRS_RANKTYPES 0x98
#define GRS_CONTEXT   0xC0

typedef void *(__attribute__((ms_abi)) *GrsCtorFn)(void *, void *);
typedef void *(__attribute__((ms_abi)) *CoreAllocFn)(void *, uint64_t,
                                                     void *, uint32_t);
typedef void *(__attribute__((ms_abi)) *GetAllocFn)(void *);

/* the Allocator is three words, {core, core, flags}, and the
   message constructor copies all three into the message */
static void *EadpAlloc(uint64_t ctx, uint64_t *allocOut, uint64_t size) {
    if (!ctx || !CanRead((void *)ctx, 8)) return NULL;
    uint64_t cvt = *(uint64_t *)ctx;
    if (!CanRead((void *)cvt, 0x48)) return NULL;
    GetAllocFn get = (GetAllocFn) * (uint64_t *)(cvt + 0x40);
    if (!get) return NULL;
    void *alloc = get((void *)ctx);
    if (!alloc || !CanRead(alloc, 0x18)) return NULL;
    uint64_t core = *(uint64_t *)alloc;
    if (!core || !CanRead((void *)core, 8)) return NULL;
    uint64_t avt = *(uint64_t *)core;
    if (!CanRead((void *)avt, 0x18)) return NULL;
    CoreAllocFn go = (CoreAllocFn) * (uint64_t *)(avt + 0x10);
    if (!go) return NULL;
    if (allocOut) *allocOut = (uint64_t)alloc;
    return go((void *)core, size, NULL, 0);
}

static void CmdMakeRequest(Resp *r, const char *line) {
    char as[32] = {0};
    sscanf(line, "%*s %31s", as);
    if (!as[0]) {
        RAppend(r, "usage: mkreq <service addr>\n");
        RAppend(r, "builds a real GetRankStatusRequest with EA's ctor\n");
        return;
    }
    uint64_t svc = ParseHex(as);
    if (!CanRead((void *)svc, 0x20)) {
        RAppend(r, "service %p unreadable\n", (void *)svc);
        return;
    }
    uint64_t ctx = ((uint64_t *)svc)[1];
    uint64_t alloc = 0;
    PLog("rpc: 1 allocating request, ctx %p", (void *)ctx);
    void *buf = EadpAlloc(ctx, &alloc, GRS_SIZE);
    if (!buf) {
        RAppend(r, "allocation failed, ctx %p\n", (void *)ctx);
        return;
    }
    memset(buf, 0, GRS_SIZE);
    void *msg = ((GrsCtorFn)ImgAddr(RVA_GRS_CTOR))(buf, (void *)alloc);
    RAppend(r, "ctx %p alloc %p buf %p msg %p\n", (void *)ctx,
            (void *)alloc, buf, msg);
    if (!msg || !CanRead(msg, GRS_SIZE)) {
        RAppend(r, "constructed object unreadable\n");
        return;
    }
    uint64_t vt = *(uint64_t *)msg;
    RAppend(r, "vptr %p, expected %p  %s\n", (void *)vt,
            (void *)ImgAddr(RVA_GRS_VT),
            vt == (uint64_t)ImgAddr(RVA_GRS_VT) ? "MATCH" : "WRONG");
    RAppend(r, "players %p..%p  rankTypes %p..%p  context %u\n",
            (void *)*(uint64_t *)((char *)msg + GRS_PLAYERS),
            (void *)*(uint64_t *)((char *)msg + GRS_PLAYERS + 8),
            (void *)*(uint64_t *)((char *)msg + GRS_RANKTYPES),
            (void *)*(uint64_t *)((char *)msg + GRS_RANKTYPES + 8),
            *(uint32_t *)((char *)msg + GRS_CONTEXT));
    PLog("mkreq: built GetRankStatusRequest at %p", msg);
}

/* ---- the RpcJob ----
   the client's getRankStatus uses the same message pair we
   need, so its descriptor and job vtable are already the right
   instantiation. only the route differs, and the route is a
   runtime string, so nothing here is invented */
#define RVA_JOB_VT      0x48ebf08
#define RVA_JOB_VT2     0x48ebe80
#define RVA_JOB_DESC    0x4f9a958
#define RVA_JOB_BASECTOR 0xd283260
#define RVA_JOB_INIT    0x18999c0
#define RVA_JOB_CLEAN1  0x183d150
#define RVA_JOB_CLEAN2  0x183d1e0
#define RVA_CB_COPY     0x17e3ee0
#define JOB_SIZE        0xD8

typedef void *(__attribute__((ms_abi)) *JobBaseCtorFn)(void *, void *);
typedef void *(__attribute__((ms_abi)) *CbCopyFn)(void *, void *);
typedef void *(__attribute__((ms_abi)) *JobInitFn)(void *, void *,
        void *, const char *, void *, void *, void *, void *);
typedef void (__attribute__((ms_abi)) *AddJobFn)(void *, void *);

static void *BuildRpcJob(uint64_t ctx, uint64_t alloc, uint32_t desc) {
    void *job = EadpAlloc(ctx, NULL, JOB_SIZE);
    if (!job) return NULL;
    (void)alloc;
    memset(job, 0, JOB_SIZE);
    ((JobBaseCtorFn)ImgAddr(RVA_JOB_BASECTOR))(job, (void *)ctx);
    char *j = (char *)job;
    *(uint64_t *)(j + 0x00) = (uint64_t)ImgAddr(RVA_JOB_VT);
    *(uint64_t *)(j + 0x70) = (uint64_t)ImgAddr(desc);
    *(uint64_t *)(j + 0x78) = (uint64_t)ImgAddr(RVA_JOB_VT2);
    *(uint64_t *)(j + 0x80) = 0;
    *(uint64_t *)(j + 0x88) = 0;
    *(uint32_t *)(j + 0x90) = 0xFFFF;
    *(uint64_t *)(j + 0xA8) = 0;
    *(uint64_t *)(j + 0xB0) = (uint64_t)ImgAddr(RVA_JOB_CLEAN1);
    *(uint64_t *)(j + 0xC8) = 0;
    *(uint64_t *)(j + 0xD0) = (uint64_t)ImgAddr(RVA_JOB_CLEAN2);
    return job;
}

/* the element of the players vector is a SharedPtr to
   protobuf.dice.operations.core.Player, whose codec survived
   because the client shares it. the control block and the
   object are one 0xA8 allocation, object inline at +0x10 */
#define RVA_PLAYER_CTOR 0x3a8ec50
#define RVA_SHARED_CTRL 0x48e81a8
#define RVA_CTRL_INIT   0x3bcb40
#define PLAYER_BLOCK    0xA8
#define PLAYER_NUCLEUS  0x70
#define PLAYER_PERSONA  0x78
#define PLAYER_NAMESPC  0x80

typedef void (__attribute__((ms_abi)) *CtrlInitFn)(void *, void *);
typedef void *(__attribute__((ms_abi)) *VecAllocFn)(void *, uint64_t,
        void *, uint32_t, uint64_t, uint32_t);

/* a vector array from the message's own vector allocator, the
   way the parser grows it: {begin, end, cap} at vecOff, the
   allocator pointer and flags at allocOff */
static void *MsgVecArray(char *msg, int allocOff, size_t bytes) {
    uint64_t vecAlloc = *(uint64_t *)(msg + allocOff);
    uint32_t vecFlags = *(uint32_t *)(msg + allocOff + 8);
    if (!vecAlloc || !CanRead((void *)vecAlloc, 8)) return NULL;
    uint64_t vvt = *(uint64_t *)vecAlloc;
    if (!CanRead((void *)vvt, 0x10)) return NULL;
    VecAllocFn valloc = (VecAllocFn) * (uint64_t *)(vvt + 8);
    void *arr = valloc((void *)vecAlloc, bytes, NULL, vecFlags, 8, 0);
    if (arr) memset(arr, 0, bytes);
    return arr;
}

static void MsgVecSet(char *msg, int vecOff, void *arr, size_t bytes) {
    *(uint64_t *)(msg + vecOff) = (uint64_t)arr;
    *(uint64_t *)(msg + vecOff + 8) = (uint64_t)arr + bytes;
    *(uint64_t *)(msg + vecOff + 0x10) = (uint64_t)arr + bytes;
}

/* one SharedPtr<Player> per captured player, built with the
   Player ctor, into the vector at vecOff */
static int MsgAddPlayers(char *msg, const RpcArgs *args, int vecOff,
                         int allocOff) {
    int n = args->nplayers;
    if (n <= 0) return 0;
    uint64_t core = *(uint64_t *)(msg + 0x58);
    uint32_t flags = *(uint32_t *)(msg + 0x60);
    if (!core || !CanRead((void *)core, 8)) return 0;
    uint64_t cvt = *(uint64_t *)core;
    if (!CanRead((void *)cvt, 0x18)) return 0;
    CoreAllocFn go = (CoreAllocFn) * (uint64_t *)(cvt + 0x10);
    uint64_t *arr = (uint64_t *)MsgVecArray(msg, allocOff, n * 0x10);
    if (!arr) return 0;
    for (int i = 0; i < n; i++) {
        const uint8_t *elem = args->players[i];
        uint64_t *ctrl = (uint64_t *)go((void *)core, PLAYER_BLOCK, NULL,
                                        flags);
        if (!ctrl) return 0;
        memset(ctrl, 0, PLAYER_BLOCK);
        char *obj = (char *)ctrl + 0x10;
        ctrl[0] = (uint64_t)ImgAddr(RVA_SHARED_CTRL);
        *(uint32_t *)((char *)ctrl + 0x08) = 1;
        *(uint32_t *)((char *)ctrl + 0x0c) = 1;
        ctrl[0x13] = core;
        *(uint32_t *)((char *)ctrl + 0xa0) = flags;
        ((GrsCtorFn)ImgAddr(RVA_PLAYER_CTOR))(obj, msg + 0x50);
        ((CtrlInitFn)ImgAddr(RVA_CTRL_INIT))(ctrl, obj);
        *(uint64_t *)(obj + PLAYER_NUCLEUS) = *(const uint64_t *)(elem + 8);
        *(uint64_t *)(obj + PLAYER_PERSONA) = *(const uint64_t *)(elem + 0);
        *(uint32_t *)(obj + PLAYER_NAMESPC) =
            *(const uint32_t *)(elem + 0x10);
        arr[i * 2] = (uint64_t)obj;
        arr[i * 2 + 1] = (uint64_t)ctrl;
    }
    MsgVecSet(msg, vecOff, arr, n * 0x10);
    return 1;
}

/* a repeated string field: 0x20 elements, sso bytes then the
   vector's allocator and flags, as the parser lays them out */
static int MsgAddStrings(char *msg, const char (*strs)[48], int n,
                         int vecOff, int allocOff) {
    if (n <= 0) return 1;
    char *arr = (char *)MsgVecArray(msg, allocOff, n * 0x20);
    if (!arr) return 0;
    uint64_t vecAlloc = *(uint64_t *)(msg + allocOff);
    uint32_t vecFlags = *(uint32_t *)(msg + allocOff + 8);
    for (int i = 0; i < n; i++) {
        char *e = arr + i * 0x20;
        size_t len = strlen(strs[i]);
        if (len < 16) {
            memcpy(e, strs[i], len);
            e[0xf] = (char)(15 - len);
        } else {
            char *heap = (char *)MsgVecArray(msg, allocOff, len + 1);
            if (!heap) return 0;
            memcpy(heap, strs[i], len + 1);
            *(uint64_t *)e = (uint64_t)heap;
            *(uint32_t *)(e + 8) = (uint32_t)len;
            *(uint32_t *)(e + 0xc) = (uint32_t)len | 0x80000000u;
        }
        *(uint64_t *)(e + 0x10) = vecAlloc;
        *(uint32_t *)(e + 0x18) = vecFlags;
    }
    MsgVecSet(msg, vecOff, arr, n * 0x20);
    return 1;
}

/* GetRankStatusRequest: players at +0x70, rank types left to
   the backend, which answers the career ladder */
static int RpcFillRankStatus(char *req, const RpcArgs *args) {
    return MsgAddPlayers(req, args, 0x70, 0x88);
}

/* GetStatsRequest: categories at +0x70, players at +0x98,
   statIds at +0xc0 left empty as the provider passes none */
static int RpcFillGetStats(char *req, const RpcArgs *args) {
    if (!MsgAddStrings(req, args->cats, args->ncats, 0x70, 0x88))
        return 0;
    return MsgAddPlayers(req, args, 0x98, 0xb0);
}
