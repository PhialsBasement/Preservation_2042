/* ---- the persistence object ----
   RpcStream::isValid() demands a live Callback::Persistence
   behind the callback's WeakPtr, or execute() ends the job */
#define RVA_PERSIST_CTRL 0x48e51f0
#define PERSIST_BLOCK    0x28
/* one SharedPtr<Persistence> for the life of the process,
   the way a provider keeps one as a member. the block is
   laid out as makeShared does it in FUN_141F10C50 */
static uint64_t g_persistObj, g_persistCtrl;

typedef void *(__attribute__((ms_abi)) *SpCtrlFn)(void *);

static void SpRelease(uint64_t ctrl) {
    if (!ctrl) return;
    uint64_t vt = *(uint64_t *)ctrl;
    if (!InterlockedDecrement((volatile LONG *)(ctrl + 8)))
        ((SpCtrlFn) * (uint64_t *)(vt + 0x08))((void *)ctrl);
    if (!InterlockedDecrement((volatile LONG *)(ctrl + 0xc)))
        ((SpCtrlFn) * (uint64_t *)(vt + 0x10))((void *)ctrl);
}

static int RpcPersistence(uint64_t hub) {
    if (g_persistCtrl) return 1;
    if (!hub || !CanRead((void *)hub, 8)) return 0;
    uint64_t hvt = *(uint64_t *)hub;
    if (!CanRead((void *)hvt, 0x48)) return 0;
    GetAllocFn get = (GetAllocFn) * (uint64_t *)(hvt + 0x40);
    char *alloc = (char *)get((void *)hub);
    if (!alloc || !CanRead(alloc, 0x18)) return 0;
    /* allocate_shared goes through the STL adapter half of
       the Allocator: core at +8, flags at +0x10 */
    uint64_t core = *(uint64_t *)(alloc + 8);
    uint32_t flags = *(uint32_t *)(alloc + 0x10);
    if (!core || !CanRead((void *)core, 8)) return 0;
    uint64_t cvt = *(uint64_t *)core;
    if (!CanRead((void *)cvt, 0x18)) return 0;
    CoreAllocFn go = (CoreAllocFn) * (uint64_t *)(cvt + 0x10);
    uint64_t *p = (uint64_t *)go((void *)core, PERSIST_BLOCK, NULL,
                                 flags);
    if (!p) return 0;
    memset(p, 0, PERSIST_BLOCK);
    p[0] = (uint64_t)ImgAddr(RVA_PERSIST_CTRL);
    *(uint32_t *)((char *)p + 0x08) = 1;
    *(uint32_t *)((char *)p + 0x0c) = 1;
    p[3] = core;
    *(uint32_t *)((char *)p + 0x20) = flags;
    ((CtrlInitFn)ImgAddr(RVA_CTRL_INIT))(p, p + 2);
    g_persistObj = (uint64_t)(p + 2);
    g_persistCtrl = (uint64_t)p;
    PLog("rpc: persistence object %p ctrl %p", (void *)g_persistObj,
         (void *)g_persistCtrl);
    return 1;
}

/* ---- the response functor ----
   RpcCallback wraps an eastl::function. its manager takes
   (to, from, op) with op 0 destroy, 1 copy, 2 move */
static void *__attribute__((ms_abi)) RpcCbManager(void *to, void *from,
                                                   int op) {
    /* the functor holds no state, so the sixteen byte local
       storage moves as plain bytes */
    if ((op == 1 || op == 2) && to && from) memcpy(to, from, 16);
    return NULL;
}

typedef void (__attribute__((ms_abi)) *MsgDtorFn)(void *, int);
typedef void (__attribute__((ms_abi)) *CoreFreeFn)(void *, void *,
                                                    uint64_t);
typedef uint64_t (__attribute__((ms_abi)) *MsgSizeFn)(void *);

/* called as (UniquePtr<Response>&, ErrorPtr&, storage) per
   FUN_14183be00, and it owns both arguments: EA's empty
   invoker FUN_14183ce60 destroys them the same way */
/* ---- resolving the provider's future ----
   the client stub returns a promise backed Future and the DICE
   grpc layer fulfils it from the RpcCallback. the pieces below
   are those exact functions, driven the way FUN_141824CC0 and
   FUN_1417FA440 drive them */
#define RVA_PROM_NEW      0x17b5a80
#define RVA_PROM_FUTURE   0x1613ee0
#define RVA_PROM_SET      0x1867510
#define RVA_GALLOC_HANDLE 0x20a8000
#define RVA_GALLOC        0x20a7fb0
#define RVA_GALLOC2       0x20a7fd0
#define RVA_FUT_MOVE      0xac4e70
#define RVA_WRAP_MGR      0xb052c0
#define RVA_WRAP_INV      0x18531c0
#define RVA_RESP_CTRL_VT  0x48ec2f8
#define RVA_VAL_OPS_OK    0xb00dd0
#define RVA_VAL_OPS_ERR   0xac2520

typedef uint64_t *(__attribute__((ms_abi)) *PromNewFn)(uint64_t *);
typedef void *(__attribute__((ms_abi)) *PromFutureFn)(void *, uint64_t *);
typedef void (__attribute__((ms_abi)) *PromSetFn)(void *, void *);
typedef void *(__attribute__((ms_abi)) *GAllocHandleFn)(void);
typedef void *(__attribute__((ms_abi)) *GAllocFn)(void *, uint64_t,
        uint64_t, uint64_t, uint64_t);
typedef void *(__attribute__((ms_abi)) *GAlloc2Fn)(uint64_t *, uint64_t,
        uint64_t);
typedef void *(__attribute__((ms_abi)) *FutMoveFn)(void *, void *);

/* game heap, zeroed, never freed: 0x30 to 0x48 bytes per call
   that the module's job reads after this frame is gone */
static uint64_t *RpcResultAlloc(int words) {
    uint64_t arena = 0;
    uint64_t *r = (uint64_t *)((GAllocFn)ImgAddr(RVA_GALLOC))(
        &arena, (uint64_t)words * 8, 8, 0, 0);
    if (r) memset(r, 0, (size_t)words * 8);
    return r;
}

/* the ops slot of a Result, FUN_140F07980 reads it at 0x28 and
   moves the 0x20 payload through it: op 1 destroy, op 2 copy,
   op 3 move. the payload is a vector the module then owns, so
   destroy is a no-op and a move leaves the source empty */
static void __attribute__((ms_abi)) RpcVecOps(int op, uint64_t *dst,
                                               uint64_t *src) {
    if (op == 1 || !dst || !src) return;
    memcpy(dst, src, 0x20);
    if (op == 3) {
        src[0] = 0;
        src[1] = 0;
        src[2] = 0;
    }
}
typedef void (__attribute__((ms_abi)) *ValOpsFn)(int, void *, void *);
typedef void (__attribute__((ms_abi)) *ErrCloneFn)(void *, uint64_t *);

static uint64_t EadpFindService(void);
static uint64_t g_eadpSvc;
