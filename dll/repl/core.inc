#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <tlhelp32.h>
#include <stdio.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
#include <stdlib.h>

#include "../bf2042_cfg.h"
#include <ctype.h>
#include <errno.h>
#include <limits.h>

#define REPL_PORT 9999
/* overridden by BF2042_REPL_PORT so two instances coexist */
static int g_replPort = REPL_PORT;
#define RESP_MAX  (1024 * 256)

static FILE    *g_log = NULL;
static uint8_t *g_imageBase = NULL;
static size_t   g_imageSize = 0;

typedef struct {
    char      name[9];
    uint8_t  *base;
    size_t    size;
    uint32_t  chars;
} Section;

static Section g_sections[64];
static int     g_nsections = 0;

static void PLog(const char *fmt, ...) {
    if (!g_log) return;
    SYSTEMTIME t;
    GetLocalTime(&t);
    fprintf(g_log, "%02u:%02u:%02u.%03u ", t.wHour, t.wMinute, t.wSecond,
            t.wMilliseconds);
    va_list ap;
    va_start(ap, fmt);
    vfprintf(g_log, fmt, ap);
    va_end(ap);
    fputc('\n', g_log);
    fflush(g_log);
}

static void MapSections(void) {
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)g_imageBase;
    IMAGE_NT_HEADERS *nt =
        (IMAGE_NT_HEADERS *)(g_imageBase + dos->e_lfanew);
    IMAGE_SECTION_HEADER *sec = IMAGE_FIRST_SECTION(nt);
    g_imageSize = nt->OptionalHeader.SizeOfImage;
    int n = nt->FileHeader.NumberOfSections;
    if (n > 64) n = 64;
    for (int i = 0; i < n; i++) {
        memcpy(g_sections[i].name, sec[i].Name, 8);
        g_sections[i].name[8] = 0;
        g_sections[i].base  = g_imageBase + sec[i].VirtualAddress;
        g_sections[i].size  = sec[i].Misc.VirtualSize;
        g_sections[i].chars = sec[i].Characteristics;
        g_nsections++;
    }
}

typedef struct {
    char  *buf;
    int    len;
    int    cap;
} Resp;

static void RInit(Resp *r) {
    r->buf = (char *)malloc(RESP_MAX);
    r->len = 0;
    r->cap = r->buf ? RESP_MAX : 0;
    if (r->buf) r->buf[0] = 0;
}

static void RFree(Resp *r) { free(r->buf); }

static void RAppend(Resp *r, const char *fmt, ...) {
    if (r->len >= r->cap - 2) return;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(r->buf + r->len, r->cap - r->len, fmt, ap);
    va_end(ap);
    if (n > 0) {
        int available = r->cap - r->len;
        r->len += n < available ? n : available - 1;
    }
}

/* cached readable ranges; avoids per-read VirtualQuery.
   a refresh builds its list off-lock and swaps it in under
   the exclusive lock; readers search under the shared one */
typedef struct { uintptr_t lo, hi; } Range;
static Range  *g_ranges = NULL;
static int     g_nranges = 0;
static SRWLOCK g_rangeLock = SRWLOCK_INIT;

static void RefreshRanges(void) {
    static volatile LONG refreshes;
    static ULONGLONG since;
    int cap = 262144, n = 0;
    Range *list = (Range *)malloc(cap * sizeof(Range));
    if (!list) return;

    MEMORY_BASIC_INFORMATION mbi;
    uint8_t *scan = NULL;
    while (VirtualQuery(scan, &mbi, sizeof(mbi))) {
        uint8_t *next = (uint8_t *)mbi.BaseAddress + mbi.RegionSize;
        if (next <= scan) break;
        if (mbi.State == MEM_COMMIT &&
            !(mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD)) && n < cap) {
            list[n].lo = (uintptr_t)mbi.BaseAddress;
            list[n].hi = (uintptr_t)mbi.BaseAddress + mbi.RegionSize;
            n++;
        }
        scan = next;
    }
    AcquireSRWLockExclusive(&g_rangeLock);
    Range *old = g_ranges;
    g_ranges = list;
    g_nranges = n;
    ReleaseSRWLockExclusive(&g_rangeLock);
    free(old);

    LONG count = InterlockedIncrement(&refreshes);
    ULONGLONG now = GetTickCount64();
    if (!since) since = now;
    if (now - since >= 10000) {
        PLog("ranges: %ld refreshes in %llu ms, %d regions", count,
             (unsigned long long)(now - since), n);
        InterlockedExchange(&refreshes, 0);
        since = now;
    }
}

static int CanRead(const void *addr, size_t len) {
    uintptr_t a = (uintptr_t)addr;
    if (a < 0x1000 || len > UINTPTR_MAX - a) return 0;
    if (!g_ranges) RefreshRanges();
    int ok = 0;
    AcquireSRWLockShared(&g_rangeLock);
    int lo = 0, hi = g_nranges - 1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (a < g_ranges[mid].lo) hi = mid - 1;
        else if (a >= g_ranges[mid].hi) lo = mid + 1;
        else { ok = (a + len) <= g_ranges[mid].hi; break; }
    }
    ReleaseSRWLockShared(&g_rangeLock);
    return ok;
}

static uint64_t SafeReadPtr(const void *addr) {
    if (!CanRead(addr, 8)) return 0;
    uint64_t val;
    memcpy(&val, addr, 8);
    return val;
}

static uint64_t ParseHex(const char *s) {
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    return strtoull(s, NULL, 16);
}

/* an address typed from Ghidra assumes the preferred base; move
   one inside the image onto where ASLR really put it. heap
   pointers, lengths and ids lie outside and pass through as is */
#define IMAGE_PREFERRED_BASE 0x140000000ULL
static uint64_t ParseAddr(const char *s) {
    uint64_t v = ParseHex(s);
    uint64_t real = (uint64_t)g_imageBase;
    if (real && real != IMAGE_PREFERRED_BASE && v >= IMAGE_PREFERRED_BASE &&
        v < IMAGE_PREFERRED_BASE + g_imageSize)
        v = v - IMAGE_PREFERRED_BASE + real;
    return v;
}

/* The game exe's parent folder, so the two builds can be told
   apart where their image offsets do not line up. */
static int InFolderNamed(const char *want) {
    char path[MAX_PATH];
    DWORD n = GetModuleFileNameA(NULL, path, sizeof path);
    if (n == 0 || n >= sizeof path) return 0;
    char *file = NULL;
    for (char *p = path; *p; p++)
        if (*p == '\\' || *p == '/') file = p;
    if (!file) return 0;
    *file = 0;                       /* drop the file, keep the folder */
    char *leaf = path;
    for (char *p = path; *p; p++)
        if (*p == '\\' || *p == '/') leaf = p + 1;
    for (const char *a = leaf, *b = want;; a++, b++) {
        char ca = *a, cb = *b;
        if (ca >= 'A' && ca <= 'Z') ca += 32;
        if (cb >= 'A' && cb <= 'Z') cb += 32;
        if (ca != cb) return 0;
        if (ca == 0) return 1;
    }
}

/* Glacier is Battlefield 6. Its image shares none of Kingston's
   RVAs, so its hooks are gated on this rather than armed blindly. */
static int TitleIsGlacier(void) {
    return InFolderNamed("Battlefield 6");
}

/* Reject the whole pattern on malformed, odd, or overlong input. */
static int ParsePattern(const char *text, uint8_t *pattern, int max) {
    int count = 0;
    while (*text) {
        while (isspace((unsigned char)*text)) text++;
        if (!*text) break;
        if (count == max || !isxdigit((unsigned char)text[0]) ||
            !isxdigit((unsigned char)text[1])) return 0;
        unsigned char a = (unsigned char)tolower((unsigned char)text[0]);
        unsigned char b = (unsigned char)tolower((unsigned char)text[1]);
        int hi = a <= '9' ? a - '0' : a - 'a' + 10;
        int lo = b <= '9' ? b - '0' : b - 'a' + 10;
        pattern[count++] = (uint8_t)((hi << 4) | lo);
        text += 2;
    }
    return count;
}
