/* the providers pass six arguments, not four: the two extra
   sit on the stack after the register four */
/* the per-player inventory notification stream the provider
   opens through slot 14. FUN_141A0BF70 subscribes error (vt+8),
   message (vt+0x10) and completion (vt+0x18) callbacks */
typedef void (__attribute__((ms_abi)) *FnMgr)(void *, void *, int);
typedef void (__attribute__((ms_abi)) *FnInv)(void *, void *);
typedef struct InvStream {
    void **vt;
    uint64_t cb[3][4];
    uint8_t key[0x18];
    volatile LONG fire;
    struct InvStream *next;
    /* the backend read that feeds it: one in flight at a time */
    int established;
    volatile LONG inflight;
    DWORD sentTick, pollTick;
} InvStream;
static const RpcMethod *RpcMethodByName(const char *name);
static InvStream *g_invStreams;
static SRWLOCK g_invLock = SRWLOCK_INIT;

static void *__attribute__((ms_abi)) InvStreamDtor(InvStream *s, int flags) {
    AcquireSRWLockExclusive(&g_invLock);
    for (InvStream **p = &g_invStreams; *p; p = &(*p)->next)
        if (*p == s) { *p = s->next; break; }
    ReleaseSRWLockExclusive(&g_invLock);
    for (int i = 0; i < 3; i++) {
        FnMgr m = (FnMgr)s->cb[i][2];
        if (m) m(s->cb[i], NULL, 0);
    }
    PLog("inv stream %p closed", (void *)s);
    if (flags & 1) HeapFree(GetProcessHeap(), 0, s);
    return s;
}

/* by-value functor argument: the callee copies it, then destroys
   the caller's temporary, as the engine's own slots do */
static void *InvStreamTake(InvStream *s, int which, uint64_t *cb) {
    if (!cb) return s;
    FnMgr m = (FnMgr)cb[2];
    if (m) m(s->cb[which], cb, 1);
    else { s->cb[which][0] = cb[0]; s->cb[which][1] = cb[1]; }
    s->cb[which][2] = cb[2];
    s->cb[which][3] = cb[3];
    if (m) m(cb, NULL, 0);
    cb[2] = 0;
    return s;
}
static void *__attribute__((ms_abi))
InvStreamOnError(InvStream *s, uint64_t *cb, void *ex) {
    (void)ex;
    return InvStreamTake(s, 0, cb);
}
static void *__attribute__((ms_abi))
InvStreamOnMessage(InvStream *s, uint64_t *cb, void *ex) {
    (void)ex;
    InvStreamTake(s, 1, cb);
    InterlockedExchange(&s->fire, 1);
    return s;
}
static void *__attribute__((ms_abi))
InvStreamOnDone(InvStream *s, uint64_t *cb, void *ex) {
    (void)ex;
    return InvStreamTake(s, 2, cb);
}
static void *g_invStreamVt[4] = {
    (void *)&InvStreamDtor, (void *)&InvStreamOnError,
    (void *)&InvStreamOnMessage, (void *)&InvStreamOnDone,
};

/* one backend read for a stream's player, carried by the stream
   in the promise word so the row's deliver gets it back */
static void InvStreamPoll(InvStream *s) {
    const RpcMethod *m = RpcMethodByName("inventoryNotifications");
    LONG head = g_rpcQHead, tail = g_rpcQTail;
    if (!m || !m->desc || tail - head >= RPC_QUEUE) return;
    RpcPending *p = &g_rpcQueue[tail % RPC_QUEUE];
    memset(p, 0, sizeof *p);
    p->method = m;
    memcpy(p->args.players[0], s->key, 0x18);
    p->args.nplayers = 1;
    p->prom[0] = (uint64_t)s;
    s->inflight = 1;
    s->sentTick = GetTickCount();
    MemoryBarrier();
    InterlockedExchange(&g_rpcQTail, tail + 1);
}

/* game thread: the first message marks the stream established
   (an empty one, delta flag +0xb8 clear, is only logged); after
   that the backend is read every two seconds for new events */
static void InvStreamTick(void) {
    InvStream *due[16], *poll[16];
    int n = 0, np = 0;
    DWORD now = GetTickCount();
    AcquireSRWLockExclusive(&g_invLock);
    for (InvStream *s = g_invStreams; s; s = s->next) {
        if (n < 16 && InterlockedExchange(&s->fire, 0)) due[n++] = s;
        else if (s->established && np < 16 &&
                 now - s->pollTick >= 2000 &&
                 (!s->inflight || now - s->sentTick >= 15000))
            poll[np++] = s;
    }
    ReleaseSRWLockExclusive(&g_invLock);
    for (int i = 0; i < np; i++) {
        poll[i]->pollTick = now;
        InvStreamPoll(poll[i]);
    }
    for (int i = 0; i < n; i++) {
        FnInv inv = (FnInv)due[i]->cb[1][3];
        if (!inv) continue;
        uint8_t msg[0xc0];
        memset(msg, 0, sizeof msg);
        PLog("inv stream %p: first message, stream established",
             (void *)due[i]);
        due[i]->established = 1;
        due[i]->pollTick = now;
        inv(msg, due[i]->cb[1]);
    }
}
