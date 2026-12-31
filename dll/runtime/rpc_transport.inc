/* fulfil the promise the way FUN_1417FA440 does: build the
   {tag, payload, ops} value, lock, set, notify, unlock. the
   setter is EA's own forwarding continuation */
static void RpcPromiseSet(uint64_t promObj, uint64_t *value) {
    uint64_t storage[2] = { promObj, 0 };
    ((PromSetFn)ImgAddr(RVA_PROM_SET))(value, storage);
}

/* promises in flight, so the response knows which row it
   belongs to. the functor storage only carries the promise */
static struct { uint64_t prom; const RpcMethod *m; } g_rpcFlight[RPC_QUEUE];

static void RpcFlightAdd(uint64_t prom, const RpcMethod *m) {
    for (int i = 0; i < RPC_QUEUE; i++)
        if (!g_rpcFlight[i].prom) {
            g_rpcFlight[i].prom = prom;
            g_rpcFlight[i].m = m;
            return;
        }
    PLog("rpc: flight table full, %s response will be dropped", m->name);
}

static const RpcMethod *RpcFlightTake(uint64_t prom) {
    if (!prom) return NULL;
    for (int i = 0; i < RPC_QUEUE; i++)
        if (g_rpcFlight[i].prom == prom) {
            const RpcMethod *m = g_rpcFlight[i].m;
            g_rpcFlight[i].prom = 0;
            g_rpcFlight[i].m = NULL;
            return m;
        }
    return NULL;
}

/* adopt the message into a SharedPtr exactly as FUN_141824CC0
   does and let GetStubResponseContinuation turn it into what
   the module wants, or move the error in as FUN_1418B6500 does */
static void RpcDeliverShared(uint64_t promObj, uint64_t *resp,
                             uint64_t *err) {
    uint64_t msg = resp[0], e = err[0];
    uint64_t value[4];
    if (msg && !e) {
        uint64_t handle = 0;
        uint64_t *ctrl = (uint64_t *)((GAlloc2Fn)ImgAddr(RVA_GALLOC2))(
            &handle, 0x28, 0);
        if (!ctrl) {
            PLog("rpc: control block allocation failed, promise left pending");
            return;
        }
        ctrl[0] = (uint64_t)ImgAddr(RVA_RESP_CTRL_VT);
        *(uint32_t *)((char *)ctrl + 0x08) = 1;
        *(uint32_t *)((char *)ctrl + 0x0c) = 1;
        ctrl[2] = msg;
        ctrl[3] = resp[1];
        ctrl[4] = handle;
        ((CtrlInitFn)ImgAddr(RVA_CTRL_INIT))(ctrl, (void *)msg);
        /* the block owns the message from here on */
        resp[0] = 0;
        value[0] = 0;
        value[1] = msg;
        value[2] = (uint64_t)ctrl;
        value[3] = (uint64_t)ImgAddr(RVA_VAL_OPS_OK);
        PLog("rpc: resolving promise %p with the response", (void *)promObj);
        RpcPromiseSet(promObj, value);
        PLog("rpc: promise resolved");
        ((ValOpsFn)ImgAddr(RVA_VAL_OPS_OK))(1, value + 1, NULL);
    } else if (e) {
        value[0] = 1;
        value[1] = e;
        value[2] = 0;
        value[3] = (uint64_t)ImgAddr(RVA_VAL_OPS_ERR);
        err[0] = 0;
        PLog("rpc: resolving promise %p with an error", (void *)promObj);
        RpcPromiseSet(promObj, value);
        PLog("rpc: promise resolved");
        ((ValOpsFn)ImgAddr(RVA_VAL_OPS_ERR))(1, value + 1, NULL);
    } else {
        PLog("rpc: empty response, promise left pending");
    }
}

static void __attribute__((ms_abi)) RpcCbInvoke(uint64_t *resp,
                                                uint64_t *err,
                                                void *storage) {
    uint64_t msg = resp[0], e = err[0];
    uint64_t promObj = storage ? ((uint64_t *)storage)[0] : 0;
    uint64_t promCtrl = storage ? ((uint64_t *)storage)[1] : 0;
    uint64_t bytes = 0;
    if (msg && CanReadNow((void *)msg, 8)) {
        uint64_t mvt = *(uint64_t *)msg;
        if (CanReadNow((void *)mvt, 8))
            bytes = ((MsgSizeFn) * (uint64_t *)mvt)((void *)msg);
    }
    const RpcMethod *m = RpcFlightTake(promObj);
    PLog("rpc: %s response arrived, message %p (%llu bytes), error %p, "
         "promise %p", m ? m->name : "manual", (void *)msg,
         (unsigned long long)bytes, (void *)e, (void *)promObj);
    /* every response so far is a vector of per player blocks at
       +0x70, SharedPtr pairs. the rank layout continues with
       statuses at +0x80 of each block, rankType at +0x70 */
    int rankShape = m && m->slot == 6;
    if (msg && CanReadNow((void *)msg, 0x80)) {
        uint64_t pb = *(uint64_t *)(msg + 0x70);
        uint64_t pe = *(uint64_t *)(msg + 0x78);
        uint64_t np = (pe > pb) ? (pe - pb) / 16 : 0;
        PLog("rpc:   players %llu", (unsigned long long)np);
        for (uint64_t i = 0; rankShape && i < np && i < 4; i++) {
            uint64_t prs = *(uint64_t *)(pb + i * 16);
            if (!prs || !CanReadNow((void *)prs, 0x90)) continue;
            uint64_t sb = *(uint64_t *)(prs + 0x80);
            uint64_t se = *(uint64_t *)(prs + 0x88);
            uint64_t ns = (se > sb) ? (se - sb) / 16 : 0;
            PLog("rpc:   player[%llu] ref %p statuses %llu",
                 (unsigned long long)i, *(void **)(prs + 0x70),
                 (unsigned long long)ns);
            for (uint64_t k = 0; k < ns && k < 4; k++) {
                uint64_t st = *(uint64_t *)(sb + k * 16);
                if (!st || !CanReadNow((void *)st, 0x80)) continue;
                uint64_t rt = *(uint64_t *)(st + 0x70);
                int rcase = (rt && CanReadNow((void *)rt, 0x78))
                            ? *(int *)(rt + 0x70) : -1;
                PLog("rpc:     status[%llu] rankType %p case %d level %llu "
                     "xp %llu", (unsigned long long)k, (void *)rt, rcase,
                     (unsigned long long)*(uint64_t *)(st + 0x80),
                     (unsigned long long)*(uint64_t *)(st + 0x90));
            }
        }
    }
    if (e && CanReadNow((void *)e, 0x40)) {
        const char *text = (const char *)(e + 0x30);
        if (*(const int8_t *)(e + 0x3f) < 0) text = *(const char **)text;
        if (CanReadNow(text, 1)) PLog("rpc: error says: %s", text);
    }

    if (promObj && CanReadNow((void *)promObj, 0x40) && m) {
        m->deliver(promObj, resp, err);
        SpRelease(promCtrl);
    } else if (promObj) {
        PLog("rpc: promise %p has no method in flight, left pending",
             (void *)promObj);
    }

    /* whatever a deliver did not take ownership of dies here */
    msg = resp[0];
    if (msg) {
        resp[0] = 0;
        uint64_t mvt = *(uint64_t *)msg;
        ((MsgDtorFn) * (uint64_t *)(mvt + 0x28))((void *)msg, 0);
        uint64_t core = resp[1];
        if (core)
            ((CoreFreeFn) * (uint64_t *)(*(uint64_t *)core + 0x18))(
                (void *)core, (void *)msg, 0);
    }
    err[0] = 0;
    SpRelease(err[1]);
    err[1] = 0;
}

/* RpcCallback per its copy ctor FUN_1417E3C20: vptr,
   WeakPtr {obj, ctrl}, groupId, two eastl::functions of
   0x20. groupId 1 is what DICE's own call wrappers use */
#define CB_WORDS 12
static void BuildRpcCallback(uint64_t *cb) {
    memset(cb, 0, CB_WORDS * 8);
    cb[0] = (uint64_t)ImgAddr(RVA_JOB_VT2);
    cb[1] = g_persistObj;
    cb[2] = g_persistCtrl;
    InterlockedIncrement((volatile LONG *)(g_persistCtrl + 0xc));
    *(uint32_t *)(cb + 3) = 1;
    cb[6] = (uint64_t)&RpcCbManager;
    cb[7] = (uint64_t)&RpcCbInvoke;
    cb[10] = 0;
    cb[11] = (uint64_t)ImgAddr(RVA_JOB_CLEAN2);
}

/* the Future handed back from the stub, built as the client
   stub FUN_141896770 builds its own: a promise from
   FUN_1417B57C0, its Future from FUN_141613C20, wrapped in a
   0x28 block {stub, innerFuture} whose invoker FUN_141852ED0
   runs EA's response conversion when the promise resolves */
static int RpcOpenFuture(void *out, const RpcMethod *m, uint64_t *promOut) {
    if (!out || !CanReadNow(out, 0x20)) return 0;
    if (!g_eadpSvc) g_eadpSvc = EadpFindService();
    if (!g_eadpSvc || !CanReadNow((void *)g_eadpSvc, 0x10)) {
        PLog("rpc: no hub service, cannot take the allocator arena");
        return 0;
    }
    g_fgObj[1] = *(uint64_t *)(g_eadpSvc + 8);

    uint64_t prom[2] = { 0, 0 };
    ((PromNewFn)ImgAddr(RVA_PROM_NEW))(prom);
    if (!prom[0] || !prom[1]) {
        PLog("rpc: promise allocation failed");
        return 0;
    }
    uint64_t inner[4] = { 0, 0, 0, 0 };
    ((PromFutureFn)ImgAddr(RVA_PROM_FUTURE))((void *)prom[0], inner);

    void *handle = ((GAllocHandleFn)ImgAddr(RVA_GALLOC_HANDLE))();
    uint64_t *block = (uint64_t *)((GAllocFn)ImgAddr(RVA_GALLOC))(
        handle, 0x28, 8, 0, 0);
    if (!block) {
        PLog("rpc: wrapper block allocation failed");
        SpRelease(prom[1]);
        return 0;
    }
    block[0] = (uint64_t)g_fgObj;
    block[3] = 0;
    block[4] = (uint64_t)ImgAddr(RVA_RET0);
    ((FutMoveFn)ImgAddr(RVA_FUT_MOVE))(block + 1, inner);

    uint64_t *f = (uint64_t *)out;
    f[0] = (uint64_t)block;
    f[1] = 0;
    f[2] = (uint64_t)ImgAddr(RVA_WRAP_MGR);
    if (m->wrapInv) f[3] = (uint64_t)ImgAddr(m->wrapInv);
    else if (m->slot == 7) f[3] = (uint64_t)&RpcRankUpdateWrapInvoke;
    else if (m->slot == FG_SLOT_QUEST_DEFS)
        f[3] = (uint64_t)&RpcQuestDefsWrapInvoke;
    else if (m->slot == FG_SLOT_QUEST_PROG)
        f[3] = (uint64_t)&RpcQuestProgressWrapInvoke;
    else if (m->slot == 20) f[3] = (uint64_t)&RpcQuestUpdateWrapInvoke;
    else if (m->slot == 21) f[3] = (uint64_t)&RpcQuestProgressWrapInvoke;
    else if (m->slot == FG_SLOT_CARD_LOADOUT)
        f[3] = (uint64_t)&RpcCardLoadoutWrapInvoke;
    else if (m->slot == FG_SLOT_INVENTORY)
        f[3] = (uint64_t)&RpcInventoryWrapInvoke;
    else f[3] = (uint64_t)&RpcStatsWrapInvoke;
    promOut[0] = prom[0];
    promOut[1] = prom[1];
    PLog("rpc: %s future %p opened, promise %p ctrl %p", m->name, block,
         (void *)prom[0], (void *)prom[1]);
    return 1;
}

/* a send that never happened must still release the promise,
   or the provider's future keeps its state alive forever */
static void RpcAbandonPromise(uint64_t *prom) {
    if (prom[1]) SpRelease(prom[1]);
    prom[0] = 0;
    prom[1] = 0;
}

/* copy the captured ClientContext into g_ctxLocal with EA's
   copy ctor. the caller destroys it with EA's dtor */
static int CtxTake(void) {
    if (g_dsDiscoverNativeHub) {
        uint64_t vt = 0, factory = 0;
        if (!g_headlessRpcLower ||
            !DsReadNative(g_headlessRpcLower, &vt, sizeof vt) ||
            vt != ImgAddr(0x48ebcd8) ||
            !DsReadNative(vt + 8, &factory, sizeof factory) ||
            factory != ImgAddr(0x189b840)) return 0;
        typedef void *(__attribute__((ms_abi)) *ContextNewFn)(void *, void *);
        memset(g_ctxLocal, 0, sizeof g_ctxLocal);
        ((ContextNewFn)factory)((void *)g_headlessRpcLower, g_ctxLocal);
        return 1;
    }
    if (!g_ctxCsInit) return 0;
    EnterCriticalSection(&g_ctxCs);
    if (!g_ctxHave) {
        LeaveCriticalSection(&g_ctxCs);
        return 0;
    }
    ((CtxCopyFn)ImgAddr(RVA_CTX_COPY))(g_ctxLocal, g_ctxCopy);
    LeaveCriticalSection(&g_ctxCs);
    return 1;
}

static int RpcSend(uint64_t svc, const RpcMethod *m, const RpcArgs *args,
                   const uint64_t *prom) {
    const char *url = m->url;
    PLog("rpc: entered for %s", url);
    if (!CanReadNow((void *)svc, 0x20)) {
        PLog("rpc: service %p unreadable", (void *)svc);
        return 0;
    }
    uint64_t ctx = ((uint64_t *)svc)[1];
    if (!RpcPersistence(ctx)) {
        g_rpcFailed++;
        PLog("rpc: persistence allocation failed, hub %p", (void *)ctx);
        return 0;
    }
    if (!CtxTake()) {
        g_rpcFailed++;
        PLog("rpc: no ClientContext captured yet (%ld seen), dropping",
             (long)g_ctxSeen);
        return 0;
    }
    PLog("rpc: context copied, userIndex %u timeout %u metadata %u "
         "options %p",
         *(uint32_t *)(g_ctxLocal + CTX_USERIDX),
         *(uint32_t *)(g_ctxLocal + CTX_TIMEOUT),
         *(uint32_t *)(g_ctxLocal + CTX_MAPSIZE),
         *(void **)(g_ctxLocal + CTX_OPTIONS));
    CtxDtorFn ctxDtor = (CtxDtorFn)ImgAddr(RVA_CTX_DTOR);

    uint64_t alloc = 0;
    PLog("rpc: 1 allocating request, ctx %p", (void *)ctx);
    /* a hand authored body gets the room its rows need */
    uint32_t room = m->raw ? RawRoom(args) : 0, size = m->reqSize + room;
    void *buf = EadpAlloc(ctx, &alloc, size);
    if (!buf) {
        g_rpcFailed++;
        PLog("rpc: allocation failed, ctx %p", (void *)ctx);
        ctxDtor(g_ctxLocal);
        return 0;
    }
    PLog("rpc: 2 buf %p alloc %p, running ctor", buf, (void *)alloc);
    memset(buf, 0, size);
    char *req = (char *)((GrsCtorFn)ImgAddr(m->reqCtor))(buf, (void *)alloc);
    if (!req) {
        g_rpcFailed++;
        PLog("rpc: request ctor returned null");
        ctxDtor(g_ctxLocal);
        return 0;
    }
    PLog("rpc: 3 request %p built", req);
    if (m->raw) RawInit(req, room);
    if (!m->fill(req, args))
        PLog("rpc: %s fill incomplete, sending as is", m->name);
    PLog("rpc: 4 request filled");

    void *job = BuildRpcJob(ctx, alloc, m->desc);
    PLog("rpc: 5 job %p", job);
    if (!job) {
        g_rpcFailed++;
        PLog("rpc: job allocation failed");
        ctxDtor(g_ctxLocal);
        return 0;
    }

    /* the network handler is a SharedPtr, pointer then
       refcount, taken straight off the live service */
    uint64_t net[2];
    net[0] = ((uint64_t *)svc)[2];
    net[1] = ((uint64_t *)svc)[3];
    if (net[1] && CanRead((void *)net[1], 0x10)) {
        InterlockedIncrement((volatile LONG *)(net[1] + 8));
        InterlockedIncrement((volatile LONG *)(net[1] + 0xc));
    }
    /* the generated stub hands the core allocator as the
       deleter, not the Allocator wrapper around it */
    uint64_t core = CanReadNow((void *)alloc, 8)
                    ? *(uint64_t *)alloc : 0;
    uint64_t uptr[2] = { (uint64_t)req, core };
    uint64_t cb[CB_WORDS];
    BuildRpcCallback(cb);
    /* the functor's local storage carries the promise to the
       response handler. the manager copies it as plain bytes */
    if (prom && prom[0]) {
        cb[4] = prom[0];
        cb[5] = prom[1];
        RpcFlightAdd(prom[0], m);
    }
    uint64_t err[2] = { 0, 0 };
    uint64_t stream[2] = { 0, 0 };

    /* initialize takes the callback and the request by value
       and destroys both itself; the context is only read */
    PLog("rpc: 6 calling initialize, clientContext %p", g_ctxLocal);
    ((JobInitFn)ImgAddr(RVA_JOB_INIT))(job, err, net, url, uptr, cb,
                                       g_ctxLocal, stream);
    PLog("rpc: 7 initialize returned, err %p", (void *)err[0]);
    ctxDtor(g_ctxLocal);
    SpRelease(net[1]);
    if (err[0]) {
        g_rpcFailed++;
        PLog("rpc: %s refused by initialize, err %p", url,
             (void *)err[0]);
        SpRelease(err[1]);
        /* the stub destroys the job it could not queue */
        ((MsgDtorFn) * (uint64_t *)(*(uint64_t *)job))(job, 0);
        if (core)
            ((CoreFreeFn) * (uint64_t *)(*(uint64_t *)core + 0x18))(
                (void *)core, job, 0);
        return 0;
    }
    uint64_t hvt = *(uint64_t *)ctx;
    if (!CanRead((void *)hvt, 0x30)) { g_rpcFailed++; return 0; }
    AddJobFn add = (AddJobFn) * (uint64_t *)(hvt + 0x28);
    uint64_t handoff[2] = { (uint64_t)job, core };
    PLog("rpc: 8 calling addJob");
    add((void *)ctx, handoff);
    PLog("rpc: 9 addJob returned");
    g_rpcSent++;
    PLog("rpc: %s queued, job %p, persistence strong %u", url, job,
         *(uint32_t *)(g_persistCtrl + 8));
    return 1;
}
