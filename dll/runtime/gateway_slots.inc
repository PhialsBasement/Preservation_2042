
static void *g_fgArg5, *g_fgArg6, *g_fgArg7, *g_fgArg8;
/* the return address into the provider that called the slot */
static void *g_fgCaller;
static void *FgCommon(int slot, void *self, void *out, void *a3,
                      void *a4, void *a5, void *a6, void *a7, void *a8) {
    g_fgCalls[slot]++;
    g_fgLastReq[slot] = (uint64_t)a3;
    PLog("gw +0x%02x self=%p out=%p a3=%p a4=%p a5=%p a6=%p from %p",
         slot * 8, self, out, a3, a4, a5, a6, g_fgCaller);
    /* every argument, whole, before anything can reuse it */
    FgCap(slot, 0, a3, FG_RAW);
    FgCap(slot, 1, a4, FG_RAW);
    FgCap(slot, 2, a5, FG_RAW);
    FgCap(slot, 3, a6, FG_RAW);
    FgPeekVec(slot, 0, "a3", a3);
    FgPeekVec(slot, 1, "a4", a4);
    FgPeekVec(slot, 3, "a6", a6);
    FgPeek("a3", a3);
    FgPeek("a4", a4);
    /* a slot with a table row gets the real call. anything else
       is answered with an empty completed future as before */
    const RpcMethod *m = g_rpcOn ? RpcMethodForSlot(slot) : NULL;
    /* the extra arguments, for captures that need them. the
       quest writes pass up to nine, the changed entries being the
       seventh of questComplete */
    g_fgArg5 = a5;
    g_fgArg6 = a6;
    g_fgArg7 = a7;
    g_fgArg8 = a8;
    if (m) return RpcStubCall(m, out, a3, a4);
    /* slot 14 is a plain getter: the inventory provider's slot 7
       (FUN_14C1AAE30) reads one stream handle back. r8 still holds
       the player key the sign-up lambda passed along */
    if (slot == 14) {
        InvStream *s = (InvStream *)HeapAlloc(GetProcessHeap(),
                                              HEAP_ZERO_MEMORY, sizeof *s);
        if (s) {
            s->vt = g_invStreamVt;
            if (a3 && CanRead(a3, 0x18)) memcpy(s->key, a3, 0x18);
            AcquireSRWLockExclusive(&g_invLock);
            s->next = g_invStreams;
            g_invStreams = s;
            ReleaseSRWLockExclusive(&g_invLock);
        }
        if (out && CanRead(out, 8)) *(void **)out = s;
        PLog("gw: slot 14 opened inventory stream %p, player %016llx",
             (void *)s, s ? (unsigned long long)*(uint64_t *)s->key : 0ULL);
        return out;
    }
    return FgDoneSlot(out, slot);
}

#define FG_SLOT(n) \
static void *__attribute__((ms_abi)) \
FgS##n(void *s, void *o, void *a, void *b, void *c, void *d, void *e, \
       void *f) { \
    g_fgCaller = __builtin_return_address(0); \
    return FgCommon(n, s, o, a, b, c, d, e, f); }

FG_SLOT(0)  FG_SLOT(1)  FG_SLOT(2)  FG_SLOT(3)
FG_SLOT(4)  FG_SLOT(5)  FG_SLOT(6)  FG_SLOT(7)
FG_SLOT(8)  FG_SLOT(9)  FG_SLOT(10) FG_SLOT(11)
FG_SLOT(12) FG_SLOT(13) FG_SLOT(14) FG_SLOT(15)
FG_SLOT(16) FG_SLOT(17) FG_SLOT(18) FG_SLOT(19)
FG_SLOT(20) FG_SLOT(21) FG_SLOT(22) FG_SLOT(23)
FG_SLOT(24) FG_SLOT(25) FG_SLOT(26) FG_SLOT(27)
FG_SLOT(28) FG_SLOT(29) FG_SLOT(30) FG_SLOT(31)

static void *const FG_HANDLERS[FG_SLOTS] = {
    FgS0,  FgS1,  FgS2,  FgS3,  FgS4,  FgS5,  FgS6,  FgS7,
    FgS8,  FgS9,  FgS10, FgS11, FgS12, FgS13, FgS14, FgS15,
    FgS16, FgS17, FgS18, FgS19, FgS20, FgS21, FgS22, FgS23,
    FgS24, FgS25, FgS26, FgS27, FgS28, FgS29, FgS30, FgS31,
};

/* aux slots +0x38 and +0x40 are sret and hand back two
   {event*, ctrl*} pairs. the rank module ctor then locks
   event+0x40 and push_backs onto the vector at event+0x20,
   so a real object is required rather than a null */
#define RVA_ALLOCATOR 0x5d64c88
/* one event per aux slot. the rank module subscribes on +0x38
   and +0x40, the persistence module on +0x30, and each
   carries a different payload, so they cannot share */
static uint64_t g_evt[16][40];
static int g_evtReady;

/* the shape EA's fire loop expects: live list at +0, its
   allocator at +0x18, pending list at +0x20, its allocator
   at +0x38, critical section at +0x40 */
static void FgMakeEvent(uint64_t *evt) {
    memset(evt, 0, 40 * 8);
    evt[3] = *(uint64_t *)ImgAddr(RVA_ALLOCATOR);
    evt[7] = *(uint64_t *)ImgAddr(RVA_ALLOCATOR);
    InitializeCriticalSection((CRITICAL_SECTION *)((char *)evt + 0x40));
}

/* subscriber nodes from the previous level stay in the event
   vectors after their modules die, and the second level's
   subscribe walked them. one fresh set per level */
static LONG g_evtGen;
static void FgResetEvents(void) {
    if (!g_evtReady) return;
    for (int i = 0; i < 16; i++) {
        DeleteCriticalSection((CRITICAL_SECTION *)((char *)g_evt[i] + 0x40));
        FgMakeEvent(g_evt[i]);
    }
    PLog("gw: persistence events rebuilt for level reset %ld",
         (long)g_dsResetSeq);
}

/* gw rebuild on|off switches the per level rebuild */
static int g_evtRebuild = 1;
static void *FgAuxPair(int slot, void *self, void *out, uint64_t *evt) {
    if (g_evtRebuild && g_evtGen != g_dsResetSeq) {
        g_evtGen = g_dsResetSeq;
        FgResetEvents();
    }
    g_auxCalls[slot]++;
    PLog("aux +0x%02x self=%p out=%p evt=%p", slot * 8, self, out,
         (void *)evt);
    if (out && CanRead(out, 0x20)) {
        uint64_t *o = (uint64_t *)out;
        o[0] = (uint64_t)evt;
        o[1] = 0;
        o[2] = (uint64_t)evt;
        o[3] = 0;
    }
    return out;
}

/* every aux slot fills its sret buffer. leaving it untouched
   handed the caller uninitialised stack, which locked as null */
#define FG_AUX(n) \
static void *__attribute__((ms_abi)) \
FgA##n(void *s, void *o, void *a, void *b) { \
    (void)a; (void)b; \
    return FgAuxPair(n, s, o, g_evt[n]); }

FG_AUX(0)  FG_AUX(1)  FG_AUX(2)  FG_AUX(3)
FG_AUX(4)  FG_AUX(5)  FG_AUX(6)  FG_AUX(7)
FG_AUX(8)  FG_AUX(9)  FG_AUX(10) FG_AUX(11)
FG_AUX(12) FG_AUX(13) FG_AUX(14) FG_AUX(15)

static void *const FG_AUXH[16] = {
    FgA0,  FgA1,  FgA2,  FgA3,  FgA4,  FgA5,  FgA6,  FgA7,
    FgA8,  FgA9,  FgA10, FgA11, FgA12, FgA13, FgA14, FgA15,
};
