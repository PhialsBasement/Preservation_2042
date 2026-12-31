/* ---- capture ring buffer ---- */

#define CAP_MAX (64 * 1024 * 1024)
static uint8_t         *g_cap = NULL;
static int              g_capLen = 0;
static CRITICAL_SECTION g_capCs;

/* continuous file streaming so nothing is lost on a crash */
static FILE        *g_capOut = NULL;
static int          g_capFlushed = 0;
static volatile int g_capRun = 0;

/* Installed by the optional runtime before any automatic hooks start. */
static int (*g_captureObserver)(uint32_t, const uint8_t *, uint32_t);
static volatile LONG g_capLog;

/* record: [dir:1][type:1][len:2][conn:8][data:len]; game thread.
   the hook stubs call this with whatever stack alignment the
   hooked site had, so the frame realigns itself before any
   aligned SSE spill */
void __attribute__((ms_abi, force_align_arg_pointer))
CapPush(uint32_t dir, uint32_t type, const uint8_t *ptr,
        uint32_t len, uint64_t conn) {
    if (g_captureObserver && g_captureObserver(dir, ptr, len)) return;
    /* regcap hits go to the log as well when asked: the capture
       buffer dies with the process, the log file survives it */
    if (g_capLog && type == 0xFE && ptr && len >= 0x200) {
        const uint64_t *rg = (const uint64_t *)ptr;
        const uint64_t *st = (const uint64_t *)(ptr + 0x100);
        PLog("hit%u: ret %p rcx %p rdx %p r8 %p r9 %p rsp %p", dir,
             (void *)conn, (void *)rg[2], (void *)rg[3], (void *)rg[8],
             (void *)rg[9], (void *)rg[4]);
        PLog("hit%u:   stack %016llx %016llx %016llx %016llx %016llx "
             "%016llx %016llx", dir, (unsigned long long)st[1],
             (unsigned long long)st[2], (unsigned long long)st[3],
             (unsigned long long)st[4], (unsigned long long)st[5],
             (unsigned long long)st[6], (unsigned long long)st[7]);
    }
    if (!g_cap || !ptr) return;
    if (len > 0x4000) len = 0x4000;
    EnterCriticalSection(&g_capCs);
    if ((size_t)g_capLen + 12 + len <= CAP_MAX) {
        uint8_t *p = g_cap + g_capLen;
        p[0] = (uint8_t)dir;
        p[1] = (uint8_t)type;
        p[2] = len & 0xFF;
        p[3] = (len >> 8) & 0xFF;
        memcpy(p + 4, &conn, 8);
        memcpy(p + 12, ptr, len);
        g_capLen += 12 + (int)len;
    }
    LeaveCriticalSection(&g_capCs);
}

/* appends new capture bytes to the open file periodically */
static DWORD WINAPI CapWriter(LPVOID param) {
    (void)param;
    while (g_capRun) {
        int len = g_capLen;
        if (g_capOut && len > g_capFlushed) {
            fwrite(g_cap + g_capFlushed, 1, len - g_capFlushed, g_capOut);
            fflush(g_capOut);
            g_capFlushed = len;
        }
        Sleep(400);
    }
    return 0;
}
