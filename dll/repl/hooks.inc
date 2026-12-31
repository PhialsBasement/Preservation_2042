
static int g_hkCap = 0;
static int g_hkPtrReg = 12, g_hkLenReg = 15, g_hkTypeReg = 14;
static int g_hkConnReg = 7;
static uint32_t g_hkDir = 0;
/* the g_hk* globals feed BuildHook: hold this from setting
   them to the build, or two threads swap hook settings */
static SRWLOCK g_hkLock = SRWLOCK_INIT;
/* nonzero: capture this many bytes from rsp, not a reg */
static uint32_t g_hkStackLen = 0;
/* nonzero: capture the 16 saved regs plus return address */
static int g_hkRegCap = 0;

static int RegIndex(const char *s) {
    static const char *n[16] = {
        "rax","rbx","rcx","rdx","rsp","rbp","rsi","rdi",
        "r8","r9","r10","r11","r12","r13","r14","r15"
    };
    for (int i = 0; i < 16; i++)
        if (_stricmp(s, n[i]) == 0) return i;
    return -1;
}

/* ---- inline hook engine ---- */

#define HK_COUNT  0x200
#define HK_RET    0x208
#define HK_FILTER 0x290

static const struct { uint8_t a, b, c; int slot; } HK_REGS[16] = {
    {0x48,0x89,0x05, 0x210}, {0x48,0x89,0x1D, 0x218},
    {0x48,0x89,0x0D, 0x220}, {0x48,0x89,0x15, 0x228},
    {0x48,0x89,0x25, 0x230}, {0x48,0x89,0x2D, 0x238},
    {0x48,0x89,0x35, 0x240}, {0x48,0x89,0x3D, 0x248},
    {0x4C,0x89,0x05, 0x250}, {0x4C,0x89,0x0D, 0x258},
    {0x4C,0x89,0x15, 0x260}, {0x4C,0x89,0x1D, 0x268},
    {0x4C,0x89,0x25, 0x270}, {0x4C,0x89,0x2D, 0x278},
    {0x4C,0x89,0x35, 0x280}, {0x4C,0x89,0x3D, 0x288},
};
static const char *HK_NAMES[16] = {
    "rax","rbx","rcx","rdx","rsp","rbp","rsi","rdi",
    "r8 ","r9 ","r10","r11","r12","r13","r14","r15"
};

#define MAXHOOKS 40
typedef struct {
    uint8_t *stub;
    uint64_t addr;
    int      len;
    uint8_t  orig[0x50];
} HookRec;
static HookRec g_hooks[MAXHOOKS];
static int     g_nhooks = 0;

static uint8_t *AllocNear(uint64_t target) {
    for (uint64_t delta = 0x10000; delta < 0x40000000; delta += 0x10000) {
        uint64_t lo = target - delta;
        void *p = VirtualAlloc((void *)(lo & ~0xFFFFULL), 0x1000,
                               MEM_COMMIT | MEM_RESERVE,
                               PAGE_EXECUTE_READWRITE);
        if (p) return (uint8_t *)p;
    }
    return NULL;
}

static void BuildHook(Resp *r, const char *line) {
    char as[64] = {0}, ns[64] = {0}, fs[64] = {0};
    sscanf(line, "%*s %63s %63s %63s", as, ns, fs);
    if (!as[0]) {
        RAppend(r, "usage: hook <addr> <stolen> [rdx_filter]\n");
        return;
    }
    uint64_t filt = fs[0] ? ParseHex(fs) : 0;
    if (g_nhooks >= MAXHOOKS) {
        RAppend(r, "hook table full\n");
        return;
    }

    uint64_t fn = ParseAddr(as);

    /* follow jmp rel32 trampolines to the real function */
    for (int guard = 0; guard < 8; guard++) {
        if (!CanRead((void *)fn, 5)) break;
        if (*(uint8_t *)fn != 0xE9) break;
        int32_t rel32;
        memcpy(&rel32, (void *)(fn + 1), 4);
        uint64_t next = fn + 5 + (int64_t)rel32;
        RAppend(r, "following trampoline %p -> %p\n",
                (void *)fn, (void *)next);
        fn = next;
    }

    for (int i = 0; i < g_nhooks; i++)
        if (g_hooks[i].addr == fn) {
            RAppend(r, "already hooked %p\n", (void *)fn);
            return;
        }

    int n = ns[0] ? (int)strtol(ns, NULL, 10) : 5;
    if (n < 5 || n > 0x50) { RAppend(r, "stolen must be 5..80\n"); return; }
    if (!CanRead((void *)fn, n)) { RAppend(r, "cannot read fn\n"); return; }

    uint8_t *s = AllocNear(fn);
    if (!s) { RAppend(r, "alloc near failed\n"); return; }
    memset(s, 0xCC, 0x1000);
    memset(s + 0x200, 0, 0x100);

    int o = 0;
    int jneAt = -1;

    if (filt) {
        *(uint64_t *)(s + HK_FILTER) = filt;
        s[o++]=0x48; s[o++]=0x3B; s[o++]=0x15;
        { int32_t d = (int32_t)(HK_FILTER - (o + 4));
          memcpy(s+o,&d,4); o+=4; }
        s[o++]=0x75; jneAt = o; s[o++]=0x00;
    }

    for (int i = 0; i < 16; i++) {
        s[o++] = HK_REGS[i].a;
        s[o++] = HK_REGS[i].b;
        s[o++] = HK_REGS[i].c;
        int32_t d = (int32_t)(HK_REGS[i].slot - (o + 4));
        memcpy(s + o, &d, 4); o += 4;
    }

    if (g_hkCap && g_hkRegCap) {
        /* regs are in slots 0x210..0x290; conn = return addr */
        /* copy 0x100 bytes of stack to slot+0x100 */
        s[o++]=0x48; s[o++]=0x8D; s[o++]=0x34; s[o++]=0x24;
        s[o++]=0x48; s[o++]=0x8D; s[o++]=0x3D;
        { int32_t d=(int32_t)(HK_REGS[0].slot+0x100-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        s[o++]=0xB9; *(uint32_t *)(s+o)=0x100; o+=4;
        s[o++]=0xF3; s[o++]=0xA4;
        s[o++]=0x48; s[o++]=0x8B; s[o++]=0x35;
        { int32_t d=(int32_t)(HK_REGS[6].slot-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        s[o++]=0x48; s[o++]=0x8B; s[o++]=0x3D;
        { int32_t d=(int32_t)(HK_REGS[7].slot-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        /* stack0 first, then align: mid-function sites
           give no alignment guarantee */
        s[o++]=0x48; s[o++]=0x8B; s[o++]=0x04; s[o++]=0x24;
        s[o++]=0x48; s[o++]=0x83; s[o++]=0xE4; s[o++]=0xF0;
        s[o++]=0x48; s[o++]=0x83; s[o++]=0xEC; s[o++]=0x30;
        s[o++]=0x48; s[o++]=0x89; s[o++]=0x44; s[o++]=0x24; s[o++]=0x20;
        s[o++]=0xB9; *(uint32_t *)(s+o)=g_hkDir; o+=4;
        s[o++]=0xBA; *(uint32_t *)(s+o)=0xFE; o+=4;
        s[o++]=0x4C; s[o++]=0x8D; s[o++]=0x05;
        { int32_t d=(int32_t)(HK_REGS[0].slot-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        s[o++]=0x41; s[o++]=0xB9; *(uint32_t *)(s+o)=0x200; o+=4;
    } else if (g_hkCap) {
        /* mid-function sites give no alignment guarantee, and
           the callee spills xmm registers with aligned stores.
           keep the old rsp in rbp: the save slots are shared by
           every hook on every thread, so they cannot hold it */
        s[o++]=0x55;
        s[o++]=0x48; s[o++]=0x89; s[o++]=0xE5;
        s[o++]=0x48; s[o++]=0x83; s[o++]=0xE4; s[o++]=0xF0;
        s[o++]=0x48; s[o++]=0x83; s[o++]=0xEC; s[o++]=0x30;
        s[o++]=0xB9; *(uint32_t *)(s+o)=g_hkDir; o+=4;
        s[o++]=0x48; s[o++]=0x8B; s[o++]=0x15;
        { int32_t d=(int32_t)(HK_REGS[g_hkTypeReg].slot-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        s[o++]=0x4C; s[o++]=0x8B; s[o++]=0x05;
        { int32_t d=(int32_t)(HK_REGS[g_hkPtrReg].slot-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        if (g_hkStackLen) {
            s[o++]=0x41; s[o++]=0xB9;
            *(uint32_t *)(s+o)=g_hkStackLen; o+=4;
        } else {
            s[o++]=0x4C; s[o++]=0x8B; s[o++]=0x0D;
            { int32_t d=(int32_t)(HK_REGS[g_hkLenReg].slot-(o+4));
              memcpy(s+o,&d,4); o+=4; }
        }
        s[o++]=0x48; s[o++]=0x8B; s[o++]=0x05;
        { int32_t d=(int32_t)(HK_REGS[g_hkConnReg].slot-(o+4));
          memcpy(s+o,&d,4); o+=4; }
        s[o++]=0x48; s[o++]=0x89; s[o++]=0x44; s[o++]=0x24; s[o++]=0x20;
    }
    if (g_hkCap) {
        s[o++]=0x48; s[o++]=0xB8;
        { void *fp=(void *)&CapPush; memcpy(s+o,&fp,8); o+=8; }
        s[o++]=0xFF; s[o++]=0xD0;
        if (g_hkRegCap) {
            /* mov rsp,[saved rsp slot] */
            s[o++]=0x48; s[o++]=0x8B; s[o++]=0x25;
            int32_t d=(int32_t)(HK_REGS[4].slot-(o+4));
            memcpy(s+o,&d,4); o+=4;
        } else {
            /* mov rsp,rbp ; pop rbp */
            s[o++]=0x48; s[o++]=0x89; s[o++]=0xEC;
            s[o++]=0x5D;
        }
        /* CapPush clobbered the volatile regs; reload them */
        static const struct { uint8_t a, b, c; int reg; } RL[6] = {
            {0x48,0x8B,0x0D, 2}, {0x48,0x8B,0x15, 3},
            {0x4C,0x8B,0x05, 8}, {0x4C,0x8B,0x0D, 9},
            {0x4C,0x8B,0x15,10}, {0x4C,0x8B,0x1D,11},
        };
        for (int i = 0; i < 6; i++) {
            s[o++]=RL[i].a; s[o++]=RL[i].b; s[o++]=RL[i].c;
            int32_t d=(int32_t)(HK_REGS[RL[i].reg].slot-(o+4));
            memcpy(s+o,&d,4); o+=4;
        }
    }

    /* rax already saved; reuse it for the return address */
    s[o++]=0x48; s[o++]=0x8B; s[o++]=0x04; s[o++]=0x24;
    s[o++]=0x48; s[o++]=0x89; s[o++]=0x05;
    { int32_t d = (int32_t)(HK_RET - (o + 4)); memcpy(s+o,&d,4); o+=4; }
    s[o++]=0x48; s[o++]=0xFF; s[o++]=0x05;
    { int32_t d = (int32_t)(HK_COUNT - (o + 4)); memcpy(s+o,&d,4); o+=4; }
    /* restore rax so the stolen bytes see the original */
    s[o++]=0x48; s[o++]=0x8B; s[o++]=0x05;
    { int32_t d = (int32_t)(HK_REGS[0].slot - (o + 4));
      memcpy(s+o,&d,4); o+=4; }

    if (jneAt >= 0) s[jneAt] = (uint8_t)(o - (jneAt + 1));

    /* copy stolen bytes, fixing rip-relative lea disps */
    memcpy(s + o, (void *)fn, n);
    for (int i = 0; i + 7 <= n; i++) {
        uint8_t b0 = s[o + i];
        if (b0 != 0x48 && b0 != 0x4C) continue;
        if (s[o + i + 1] != 0x8D) continue;
        if ((s[o + i + 2] & 0xC7) != 0x05) continue;
        int32_t d;
        memcpy(&d, s + o + i + 3, 4);
        uint64_t tgt = fn + i + 7 + (int64_t)d;
        int64_t nd = (int64_t)tgt - (int64_t)(s + o + i + 7);
        if (nd > 0x7FFFFFFFLL || nd < -0x7FFFFFFFLL) {
            RAppend(r, "lea fixup out of range\n");
            return;
        }
        int32_t nd32 = (int32_t)nd;
        memcpy(s + o + i + 3, &nd32, 4);
        RAppend(r, "fixed rip-lea at +%d -> %p\n", i, (void *)tgt);
    }
    o += n;

    s[o++]=0xFF; s[o++]=0x25;
    *(int32_t *)(s+o)=0; o+=4;
    *(uint64_t *)(s+o) = fn + n;

    int64_t rel = (int64_t)s - (int64_t)(fn + 5);
    if (rel > 0x7FFFFFFFLL || rel < -0x7FFFFFFFLL) {
        RAppend(r, "stub too far\n"); return;
    }

    DWORD old;
    if (!VirtualProtect((void *)fn, n, PAGE_EXECUTE_READWRITE, &old)) {
        RAppend(r, "VirtualProtect failed %lu\n", GetLastError());
        return;
    }
    HookRec *h = &g_hooks[g_nhooks];
    memcpy(h->orig, (void *)fn, n);
    uint8_t patch[0x50];
    memset(patch, 0x90, n);
    patch[0] = 0xE9;
    *(int32_t *)(patch + 1) = (int32_t)rel;
    memcpy((void *)fn, patch, n);
    VirtualProtect((void *)fn, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)fn, n);

    h->stub = s; h->addr = fn; h->len = n;
    g_nhooks++;
    RAppend(r, "hooked %p -> stub %p, stole %d, ret %p (slot %d)\n",
            (void *)fn, s, n, (void *)(fn + n), g_nhooks - 1);
}

static void CmdHook(Resp *r, const char *line) {
    g_hkCap = 0;
    g_hkStackLen = 0;
    g_hkRegCap = 0;
    BuildHook(r, line);
}

/* records dir=3 type=0xFE: 16 regs, conn=return address */
static void CmdRegCap(Resp *r, const char *line) {
    char as[64]={0}, ss[64]={0}, is[8]={0};
    sscanf(line, "%*s %63s %63s %7s", as, ss, is);
    if (!as[0] || !ss[0]) {
        RAppend(r, "usage: regcap <addr> <stolen> [id]\n");
        return;
    }
    g_hkDir = is[0] ? (uint32_t)strtoul(is, NULL, 10) : 3;
    if (g_hkDir < 3 || g_hkDir > 255) g_hkDir = 3;
    g_hkCap = 1;
    g_hkRegCap = 1;
    char buf[160];
    snprintf(buf, sizeof(buf), "regcap %s %s", as, ss);
    BuildHook(r, buf);
    g_hkRegCap = 0;
}

/* records dir=2, conn=rdx and <bytes> of stack at each hit */
static void CmdStackCap(Resp *r, const char *line) {
    char as[64]={0}, ss[64]={0}, ls[16]={0};
    sscanf(line, "%*s %63s %63s %15s", as, ss, ls);
    if (!as[0] || !ss[0]) {
        RAppend(r, "usage: stackcap <addr> <stolen> [hexbytes]\n");
        return;
    }
    uint32_t n = ls[0] ? (uint32_t)ParseHex(ls) : 0x800;
    if (n < 8 || n > 0x4000) { RAppend(r, "bytes 8..4000\n"); return; }
    g_hkPtrReg = 4; g_hkTypeReg = 2; g_hkConnReg = 3;
    g_hkDir = 2;
    g_hkStackLen = n;
    g_hkCap = 1;
    g_hkRegCap = 0;
    char buf[160];
    snprintf(buf, sizeof(buf), "stackcap %s %s", as, ss);
    BuildHook(r, buf);
    g_hkStackLen = 0;
}

/* fixed length capture of whatever a register points at, for
   arguments whose size is known but held in no register */
static void CmdMemCap(Resp *r, const char *line) {
    char as[64]={0}, ss[64]={0}, rs[8]={0}, ls[16]={0};
    sscanf(line, "%*s %63s %63s %7s %15s", as, ss, rs, ls);
    if (!as[0] || !ss[0] || !rs[0]) {
        RAppend(r, "usage: memcap <addr> <stolen> <reg> [hexbytes]\n");
        return;
    }
    int reg = RegIndex(rs);
    if (reg < 0) { RAppend(r, "bad reg name\n"); return; }
    uint32_t n = ls[0] ? (uint32_t)ParseHex(ls) : 0x40;
    if (n < 8 || n > 0x4000) { RAppend(r, "bytes 8..4000\n"); return; }
    g_hkPtrReg = reg; g_hkTypeReg = 2; g_hkConnReg = 3;
    g_hkDir = 3;
    g_hkStackLen = n;
    g_hkCap = 1;
    g_hkRegCap = 0;
    char buf[160];
    snprintf(buf, sizeof(buf), "memcap %s %s", as, ss);
    BuildHook(r, buf);
    g_hkStackLen = 0;
}

static void CmdCapHook(Resp *r, const char *line) {
    char as[64]={0}, ss[64]={0}, pr[8]={0}, lr[8]={0};
    char tr[8]={0}, cr[8]={0}, ds[8]={0};
    sscanf(line, "%*s %63s %63s %7s %7s %7s %7s %7s",
           as, ss, pr, lr, tr, cr, ds);
    if (!as[0] || !ss[0]) {
        RAppend(r, "usage: caphook <addr> <stolen> "
                   "[ptrReg lenReg typeReg connReg dir]\n");
        return;
    }
    g_hkPtrReg  = pr[0] ? RegIndex(pr) : 12;
    g_hkLenReg  = lr[0] ? RegIndex(lr) : 15;
    g_hkTypeReg = tr[0] ? RegIndex(tr) : 14;
    g_hkConnReg = cr[0] ? RegIndex(cr) : 7;
    if (g_hkPtrReg < 0 || g_hkLenReg < 0 ||
        g_hkTypeReg < 0 || g_hkConnReg < 0) {
        RAppend(r, "bad reg name\n");
        return;
    }
    g_hkDir = ds[0] ? (uint32_t)strtoul(ds, NULL, 10) : 0;
    g_hkCap = 1;
    g_hkStackLen = 0;
    g_hkRegCap = 0;
    char buf[160];
    snprintf(buf, sizeof(buf), "caphook %s %s", as, ss);
    BuildHook(r, buf);
}
