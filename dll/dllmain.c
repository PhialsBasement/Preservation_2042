#include <windows.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

#include "bf2042_cfg.h"
#include "bf2042_cores.h"
#include "bf2042_guard.h"
#include "bf2042_launch.h"
#include "bf2042_launcher.h"

#ifdef _WIN64
#define PATCH_LEN 12
#else
#define PATCH_LEN 6
#endif

static void write_jmp(void *target, void *detour) {
#ifdef _WIN64
    unsigned char st[PATCH_LEN] = {0x48,0xB8,0,0,0,0,0,0,0,0,0xFF,0xE0};
    memcpy(st + 2, &detour, sizeof(void *));
#else
    unsigned char st[PATCH_LEN] = {0x68,0,0,0,0,0xC3};
    memcpy(st + 1, &detour, 4);
#endif
    DWORD old;
    if (VirtualProtect(target, PATCH_LEN, PAGE_EXECUTE_READWRITE, &old)) {
        memcpy(target, st, PATCH_LEN);
        VirtualProtect(target, PATCH_LEN, old, &old);
        FlushInstructionCache(GetCurrentProcess(), target, PATCH_LEN);
    }
}

static void restore(void *target, const unsigned char *save) {
    DWORD old;
    if (VirtualProtect(target, PATCH_LEN, PAGE_EXECUTE_READWRITE, &old)) {
        memcpy(target, save, PATCH_LEN);
        VirtualProtect(target, PATCH_LEN, old, &old);
        FlushInstructionCache(GetCurrentProcess(), target, PATCH_LEN);
    }
}

/* ---- single-instance bypass ----
   The engine guards against a second copy with a named mutex: it
   creates the mutex, and if CreateMutex reports it already existed it
   bails. Hiding ERROR_ALREADY_EXISTS on named mutexes makes each
   instance believe it is the first. Opt-in via BF2042_MULTI, so a
   normal single launch is left alone. */

typedef HANDLE (WINAPI *CreateMutexA_t)(LPSECURITY_ATTRIBUTES, BOOL, LPCSTR);
typedef HANDLE (WINAPI *CreateMutexW_t)(LPSECURITY_ATTRIBUTES, BOOL, LPCWSTR);

static CRITICAL_SECTION g_mtxCs;
static void *g_cma_addr;
static unsigned char g_cma_orig[PATCH_LEN];
static void *g_cmw_addr;
static unsigned char g_cmw_orig[PATCH_LEN];

static HANDLE WINAPI d_CreateMutexA(LPSECURITY_ATTRIBUTES sa, BOOL own,
                                    LPCSTR nm) {
    EnterCriticalSection(&g_mtxCs);
    restore(g_cma_addr, g_cma_orig);
    HANDLE h = ((CreateMutexA_t)g_cma_addr)(sa, own, nm);
    if (nm) SetLastError(ERROR_SUCCESS);
    write_jmp(g_cma_addr, (void *)&d_CreateMutexA);
    LeaveCriticalSection(&g_mtxCs);
    return h;
}

static HANDLE WINAPI d_CreateMutexW(LPSECURITY_ATTRIBUTES sa, BOOL own,
                                    LPCWSTR nm) {
    EnterCriticalSection(&g_mtxCs);
    restore(g_cmw_addr, g_cmw_orig);
    HANDLE h = ((CreateMutexW_t)g_cmw_addr)(sa, own, nm);
    if (nm) SetLastError(ERROR_SUCCESS);
    write_jmp(g_cmw_addr, (void *)&d_CreateMutexW);
    LeaveCriticalSection(&g_mtxCs);
    return h;
}

static void install_multi(void) {
    char v[8];
    if (CfgGet("BF2042_MULTI", v, sizeof(v)) == 0) return;
    InitializeCriticalSection(&g_mtxCs);
    // CreateMutex lives in kernelbase on modern Windows and Wine;
    // a kernel32 import forwards to that same address
    HMODULE k = GetModuleHandleA("kernelbase.dll");
    if (!k) k = GetModuleHandleA("kernel32.dll");
    if (!k) return;
    g_cma_addr = (void *)GetProcAddress(k, "CreateMutexA");
    if (g_cma_addr) {
        memcpy(g_cma_orig, g_cma_addr, PATCH_LEN);
        write_jmp(g_cma_addr, (void *)&d_CreateMutexA);
    }
    g_cmw_addr = (void *)GetProcAddress(k, "CreateMutexW");
    if (g_cmw_addr) {
        memcpy(g_cmw_orig, g_cmw_addr, PATCH_LEN);
        write_jmp(g_cmw_addr, (void *)&d_CreateMutexW);
    }
}

static void install_bind(void);

static void install_hooks(void) {
    patch_launch_check();
    /* before the game runs a line of its own */
    install_bind();
    install_multi();
}

/* ---- EA host redirect: point service domains at our server ---- */

static void rlog(const char *msg) {
    HANDLE f = CreateFileA("bf2042_redirect.log", FILE_APPEND_DATA,
                           FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                           OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) return;
    SetFilePointer(f, 0, NULL, FILE_END);
    DWORD w;
    WriteFile(f, msg, (DWORD)strlen(msg), &w, NULL);
    WriteFile(f, "\n", 1, &w, NULL);
    CloseHandle(f);
}

/* where EA hostnames are sent. BF2042_REDIRECT=1 keeps this
   machine; give it an address or a name to reach a server on
   another box */
static char REDIRECT_TO[128] = "127.0.0.1";

static void set_redirect_target(const char *value) {
    if (value == NULL || value[0] == 0) return;
    if (strchr(value, '.') == NULL && strchr(value, ':') == NULL) return;
    size_t len = strlen(value);
    if (len >= sizeof(REDIRECT_TO)) return;
    memcpy(REDIRECT_TO, value, len + 1);
}

static int host_ci_has(const char *h, const char *needle) {
    size_t hl = strlen(h), nl = strlen(needle);
    if (nl > hl) return 0;
    for (size_t i = 0; i + nl <= hl; i++) {
        size_t j = 0;
        for (; j < nl; j++) {
            char a = h[i + j], b = needle[j];
            if (a >= 'A' && a <= 'Z') a += 32;
            if (b >= 'A' && b <= 'Z') b += 32;
            if (a != b) break;
        }
        if (j == nl) return 1;
    }
    return 0;
}

static int is_ea_host(const char *h) {
    if (!h) return 0;
    static const char *m[] = {
        "ea.com", "eadp", "easports", "gosredirector", "blaze",
        "battlelog", "battlefield", "frostbite", "dice.se", "kingston",
    };
    for (size_t i = 0; i < sizeof(m) / sizeof(m[0]); i++)
        if (host_ci_has(h, m[i])) return 1;
    return 0;
}

typedef int (WINAPI *getaddrinfo_t)(const char *, const char *,
                                    const void *, void **);
typedef void *(WINAPI *gethostbyname_t)(const char *);

static CRITICAL_SECTION g_redirCs;
static void *g_gai_addr;
static unsigned char g_gai_orig[PATCH_LEN];
static void *g_ghbn_addr;
static unsigned char g_ghbn_orig[PATCH_LEN];

static int WINAPI d_getaddrinfo(const char *node, const char *service,
                                const void *hints, void **res) {
    EnterCriticalSection(&g_redirCs);
    const char *use = node;
    if (is_ea_host(node)) {
        char line[256];
        wsprintfA(line, "getaddrinfo %s -> %s", node, REDIRECT_TO);
        rlog(line);
        use = REDIRECT_TO;
    }
    restore(g_gai_addr, g_gai_orig);
    int r = ((getaddrinfo_t)g_gai_addr)(use, service, hints, res);
    write_jmp(g_gai_addr, (void *)&d_getaddrinfo);
    LeaveCriticalSection(&g_redirCs);
    return r;
}

static void *WINAPI d_gethostbyname(const char *name) {
    EnterCriticalSection(&g_redirCs);
    const char *use = name;
    if (is_ea_host(name)) {
        char line[256];
        wsprintfA(line, "gethostbyname %s -> %s", name, REDIRECT_TO);
        rlog(line);
        use = REDIRECT_TO;
    }
    restore(g_ghbn_addr, g_ghbn_orig);
    void *r = ((gethostbyname_t)g_ghbn_addr)(use);
    write_jmp(g_ghbn_addr, (void *)&d_gethostbyname);
    LeaveCriticalSection(&g_redirCs);
    return r;
}

typedef int (WINAPI *connect_t)(UINT_PTR, const void *, int);
static void *g_conn_addr;
static unsigned char g_conn_orig[PATCH_LEN];

// A backend sharing its box with someone else's web server
// cannot have 443, and the game always asks for 443. Moving the
// https services and sending them there from here keeps that
// box's own proxy untouched. Only the redirect target is moved.
static unsigned g_https_to;

// winsock is absent from this shim, so the target is compared as
// four plain bytes. A name rather than an address parses to
// nothing and the port is left alone.
static int parse_dotted(const char *text, unsigned char *out) {
    unsigned part = 0;
    int digits = 0, seen = 0;
    for (const char *p = text;; p++) {
        if (*p >= '0' && *p <= '9') {
            part = part * 10 + (unsigned)(*p - '0');
            if (part > 255 || ++digits > 3) return 0;
            continue;
        }
        if (*p == '.' || *p == '\0') {
            if (!digits || seen > 3) return 0;
            out[seen++] = (unsigned char)part;
            part = 0; digits = 0;
            if (*p == '\0') return seen == 4;
            continue;
        }
        return 0;
    }
}

static int WINAPI d_connect(UINT_PTR sck, const void *name, int namelen) {
    unsigned char copy[32];
    const void *use = name;
    if (name && namelen >= 8) {
        const unsigned char *sa = (const unsigned char *)name;
        if (sa[0] == 2) { /* AF_INET */
            unsigned port = (sa[2] << 8) | sa[3];
            char line[128];
            wsprintfA(line, "connect -> %u.%u.%u.%u:%u",
                      sa[4], sa[5], sa[6], sa[7], port);
            rlog(line);
            if (g_https_to && port == 443 && namelen <= (int)sizeof copy) {
                unsigned char want[4];
                if (parse_dotted(REDIRECT_TO, want) &&
                    want[0] == sa[4] && want[1] == sa[5] &&
                    want[2] == sa[6] && want[3] == sa[7]) {
                    memcpy(copy, name, namelen);
                    copy[2] = (unsigned char)(g_https_to >> 8);
                    copy[3] = (unsigned char)(g_https_to & 0xff);
                    use = copy;
                    wsprintfA(line, "  443 moved to %u", g_https_to);
                    rlog(line);
                }
            }
        }
    }
    EnterCriticalSection(&g_redirCs);
    restore(g_conn_addr, g_conn_orig);
    int r = ((connect_t)g_conn_addr)(sck, use, namelen);
    write_jmp(g_conn_addr, (void *)&d_connect);
    LeaveCriticalSection(&g_redirCs);
    return r;
}

/* A second client on this machine cannot bind the tunnel port the
   first one holds, so its mesh to the match host never comes up.
   BF2042_CLIENT_PORT moves this instance's bind to a free port. */
typedef int (WINAPI *bind_t)(UINT_PTR, const void *, int);
static void *g_bind_addr;
static unsigned char g_bind_orig[PATCH_LEN];
static unsigned g_tunnel_from = 3659;
static unsigned g_tunnel_to;

static int WINAPI d_bind(UINT_PTR sck, const void *name, int namelen) {
    unsigned char copy[32];
    const void *use = name;
    if (name && namelen >= 8 && namelen <= (int)sizeof copy) {
        const unsigned char *sa = (const unsigned char *)name;
        unsigned port = (sa[2] << 8) | sa[3];
        char line[128];
        /* the tunnel socket is AF_INET6 with a mapped address, so
           both families count; the port sits in the same place */
        int inet = (sa[0] == 2 || sa[0] == 23);
        if (inet && port == g_tunnel_from && g_tunnel_to) {
            memcpy(copy, name, namelen);
            copy[2] = (unsigned char)(g_tunnel_to >> 8);
            copy[3] = (unsigned char)(g_tunnel_to & 0xff);
            use = copy;
            wsprintfA(line, "bind %u -> %u for this instance",
                      port, g_tunnel_to);
            rlog(line);
        } else if (inet && port == g_tunnel_from) {
            wsprintfA(line, "bind %u family %u (kept)", port, sa[0]);
            rlog(line);
        }
    }
    EnterCriticalSection(&g_redirCs);
    restore(g_bind_addr, g_bind_orig);
    int r = ((bind_t)g_bind_addr)(sck, use, namelen);
    write_jmp(g_bind_addr, (void *)&d_bind);
    LeaveCriticalSection(&g_redirCs);
    return r;
}

static LONG g_csReady = 0;

static void ensure_cs(void) {
    if (InterlockedExchange(&g_csReady, 1) == 0)
        InitializeCriticalSection(&g_redirCs);
}

/* armed at load: the SDK binds its tunnel before the game calls
   anything this DLL exports, so arming later missed the bind and
   a second client on this machine ended up with no socket */
static LONG g_bindArmed = 0;

static void install_bind(void) {
    if (InterlockedExchange(&g_bindArmed, 1)) return;
    char port[16] = "";
    if (CfgGet("BF2042_CLIENT_PORT", port, sizeof port) > 0 && port[0])
        g_tunnel_to = (unsigned)atoi(port);
    char from[16] = "";
    if (CfgGet("BF2042_TUNNEL_FROM", from, sizeof from) > 0 && from[0])
        g_tunnel_from = (unsigned)atoi(from);
    HMODULE ws = GetModuleHandleA("ws2_32.dll");
    if (!ws) ws = LoadLibraryA("ws2_32.dll");
    if (!ws) return;
    ensure_cs();
    g_bind_addr = (void *)GetProcAddress(ws, "bind");
    if (!g_bind_addr) return;
    memcpy(g_bind_orig, g_bind_addr, PATCH_LEN);
    write_jmp(g_bind_addr, (void *)&d_bind);
    char line[96];
    wsprintfA(line, "hooked bind at load, tunnel %u -> %u",
              g_tunnel_from, g_tunnel_to);
    rlog(line);
}

static LONG g_redirArmed = 0;

static void install_redirect(void) {
    if (InterlockedExchange(&g_redirArmed, 1)) return;
    ensure_cs();
    HMODULE ws = GetModuleHandleA("ws2_32.dll");
    if (!ws) ws = LoadLibraryA("ws2_32.dll");
    if (!ws) { rlog("ws2_32 not found"); return; }
    char note[192];
    wsprintfA(note, "redirecting EA hosts to %s", REDIRECT_TO);
    rlog(note);
    g_gai_addr = (void *)GetProcAddress(ws, "getaddrinfo");
    if (g_gai_addr) {
        memcpy(g_gai_orig, g_gai_addr, PATCH_LEN);
        write_jmp(g_gai_addr, (void *)&d_getaddrinfo);
        rlog("hooked getaddrinfo");
    }
    g_ghbn_addr = (void *)GetProcAddress(ws, "gethostbyname");
    if (g_ghbn_addr) {
        memcpy(g_ghbn_orig, g_ghbn_addr, PATCH_LEN);
        write_jmp(g_ghbn_addr, (void *)&d_gethostbyname);
        rlog("hooked gethostbyname");
    }
    g_conn_addr = (void *)GetProcAddress(ws, "connect");
    if (g_conn_addr) {
        memcpy(g_conn_orig, g_conn_addr, PATCH_LEN);
        write_jmp(g_conn_addr, (void *)&d_connect);
        rlog("hooked connect");
    }
    install_bind();
}

static HMODULE g_real;

static void ensure_real(void) {
    if (g_real) return;
    char path[MAX_PATH];
    UINT n = GetSystemDirectoryA(path, MAX_PATH);
    if (n && n + 13 < MAX_PATH) {
        memcpy(path + n, "\\dinput8.dll", 13);
        g_real = LoadLibraryA(path);
    }
}

static FARPROC realproc(const char *nm) {
    ensure_real();
    return g_real ? GetProcAddress(g_real, nm) : NULL;
}

static void maybe_start_repl(void);

HRESULT WINAPI DirectInput8Create(void *a, DWORD b, void *c, void **d, void *e) {
    typedef HRESULT (WINAPI *fn)(void *, DWORD, void *, void **, void *);
    static fn p;
    maybe_start_repl();
    if (!p) p = (fn)(void *)realproc("DirectInput8Create");
    return p ? p(a, b, c, d, e) : E_FAIL;
}

HRESULT WINAPI DllCanUnloadNow(void) {
    typedef HRESULT (WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)realproc("DllCanUnloadNow");
    return p ? p() : S_FALSE;
}

HRESULT WINAPI DllGetClassObject(REFCLSID rclsid, REFIID riid, LPVOID *ppv) {
    typedef HRESULT (WINAPI *fn)(REFCLSID, REFIID, LPVOID *);
    static fn p;
    maybe_start_repl();
    if (!p) p = (fn)(void *)realproc("DllGetClassObject");
    return p ? p(rclsid, riid, ppv) : E_FAIL;
}

HRESULT WINAPI DllRegisterServer(void) {
    typedef HRESULT (WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)realproc("DllRegisterServer");
    return p ? p() : E_FAIL;
}

HRESULT WINAPI DllUnregisterServer(void) {
    typedef HRESULT (WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)realproc("DllUnregisterServer");
    return p ? p() : E_FAIL;
}

void *WINAPI GetdfDIJoystick(void) {
    typedef void *(WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)realproc("GetdfDIJoystick");
    return p ? p() : NULL;
}

// loading a DLL under the loader lock stalls the game
static DWORD WINAPI load_repl(LPVOID p) {
    (void)p;
    Sleep(2000);
    LoadLibraryA("bf2042_repl.dll");
    return 0;
}

static LONG g_replStarted = 0;

// The settings names register during engine start, which is over
// before the debugger DLL is loaded two seconds in, so the gate
// the registry builder tests is forced here instead.
// 3010f49  f6 c1 01  test cl,1  ->  f6 c0 ff  test al,0xff
#define RVA_CMD_GATE 0x30111ca

static void unlock_server_commands(void) {
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    if (!base) return;
    unsigned char *at = base + RVA_CMD_GATE;
    static const unsigned char orig[2] = {0xc1, 0x01};
    static const unsigned char want[2] = {0xc0, 0xff};
    DWORD old;
    if (!memcmp(at, want, 2)) return;
    if (memcmp(at, orig, 2)) return;
    if (!VirtualProtect(at, 2, PAGE_EXECUTE_READWRITE, &old)) return;
    memcpy(at, want, 2);
    VirtualProtect(at, 2, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 2);
}

// A dedicated server wants the plain Win32Window the engine
// still carries, rather than the render window built on top of
// it. The stripped Win32ServerWindow was only a console window
// painting logs over that same base, so this leaves the base
// constructor's vtable in place instead of letting the render
// subclass overwrite it:
//   142e40d29  call  <Win32Window ctor>
//   142e40d2e  lea   rax,[render vtable]     <- silenced
//   142e40d41  mov   [rbx],rax               <- silenced
//   142e40d4a  or    [rbx+0x188],0xcf0000    <- render flags
#define RVA_RENDERWND_VT   0x2e40fae
#define RVA_RENDERWND_SET  0x2e40fc1
#define RVA_RENDERWND_FLAG 0x2e40fca

// initMainWindow looks its window class up by reflection name
// hash, and the hash is a plain immediate. Win32SharedSurfaceWindow
// survives in retail where Win32ServerWindow and Win32ConsoleWindow
// were compiled out: its create virtual takes a synthetic handle
// from a counter and calls CreateWindowEx not at all, and it never
// sets the 0xcf0000 render flags. So the engine is asked for that
// class instead, and nothing downstream decides it has a render
// window. Names hash as sha256(lower(name) + "1030") bytes 28..32.
//   1507d25dd  c7 44 24 20 a6 2c 08 7d  mov [rsp+0x20], Win32RenderWindow
//   1507d25e1              5f f8 a9 c3  -> Win32SharedSurfaceWindow
#define RVA_WINDOW_CLASS_HASH 0x10cd9255

// The screen is built with no window at all. Its builder already
// handles that: "if (hwnd == 0) screen[8] = 0" skips the DXGI
// factory call, the descriptor query and the window resize, and
// builds everything else as usual. So the surface is refused
// where the engine expects a refusal, rather than by breaking a
// call it has already committed to.
//   142da2f32  4c 8b 85 70 01 00 00  mov r8,[rbp+0x170]
//           -> 4d 31 c0 0f 1f 40 00  xor r8,r8 ; nop
#define RVA_SCREEN_HWND 0x2da31b2

static int poke(unsigned char *at, const unsigned char *orig,
                const unsigned char *want, int len) {
    DWORD old;
    if (!memcmp(at, want, len)) return 1;
    if (memcmp(at, orig, len)) return 0;
    if (!VirtualProtect(at, len, PAGE_EXECUTE_READWRITE, &old)) return 0;
    memcpy(at, want, len);
    VirtualProtect(at, len, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, len);
    return 1;
}

static void use_server_window(int flags_only) {
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    if (!base) return;
    static const unsigned char lea_orig[7] =
        {0x48, 0x8d, 0x05, 0xb3, 0x22, 0x07, 0x02};
    static const unsigned char lea_nop[7] =
        {0x0f, 0x1f, 0x80, 0x00, 0x00, 0x00, 0x00};
    static const unsigned char set_orig[3] = {0x48, 0x89, 0x03};
    static const unsigned char set_nop[3] = {0x0f, 0x1f, 0x00};
    static const unsigned char flag_orig[10] =
        {0x81, 0x8b, 0x88, 0x01, 0x00, 0x00, 0x00, 0x00, 0xcf, 0x00};
    static const unsigned char flag_zero[10] =
        {0x81, 0x8b, 0x88, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00};
    // the flags alone first: it changes what the window asks for
    // without changing what the object is
    if (!poke(base + RVA_RENDERWND_FLAG, flag_orig, flag_zero, 10)) {
        rlog("server window: render flags already changed, left alone");
        return;
    }
    if (flags_only) {
        rlog("server window: render flags cleared");
        return;
    }
    static const unsigned char hash_orig[4] = {0xa6, 0x2c, 0x08, 0x7d};
    static const unsigned char hash_want[4] = {0x5f, 0xf8, 0xa9, 0xc3};
    if (poke(base + RVA_WINDOW_CLASS_HASH, hash_orig, hash_want, 4)) {
        rlog("server window: built as Win32SharedSurfaceWindow");
        return;
    }
    rlog("server window: the class hash did not match, falling back");
    if (poke(base + RVA_RENDERWND_VT, lea_orig, lea_nop, 7) &&
        poke(base + RVA_RENDERWND_SET, set_orig, set_nop, 3))
        rlog("server window: the window stays a plain Win32Window");
    else
        rlog("server window: the vtable store did not match, flags only");
}

// The job manager builds one worker per set bit of the process
// affinity mask with bit 0 reserved (FUN_14274e770: mask =
// affinity & 0xfffffffe, one thread per bit), so the pool is
// sized by affinity rather than by ThreadSettings. Narrowing the
// mask is the whole lever, and it costs one call.
static void pin_job_threads(int cores) {
    DWORD_PTR mine = 0, system = 0;
    if (cores >= 64) return;
    if (!GetProcessAffinityMask(GetCurrentProcess(), &mine, &system)) return;
    DWORD_PTR want = CoresForServer(system, cores);
    if (want) SetProcessAffinityMask(GetCurrentProcess(), want);
}

static int hosting_role(void) {
    char role[128];
    return (CfgGet("BF2042_SERVER_ONLY", role, sizeof role) > 0 &&
            role[0] && role[0] != '0') ||
           (CfgGet("BF2042_SERVER_OF", role, sizeof role) > 0 && role[0]);
}

/* The engine counts CPUs once, when it builds its workers. Later
 * than this and it makes one for every CPU in the machine. */
static void pin_server(void) {
    char v[16];
    if (!hosting_role()) return;
    if (CfgGet("BF2042_JOBTHREADS", v, sizeof v) <= 0) return;
    int want = atoi(v);
    if (want > 0) pin_job_threads(want);
}

static int g_headlessActive;

static void maybe_start_repl(void) {
    char v[128];
    if (CfgOn("BF2042_SERVERCMDS")) unlock_server_commands();
    // the window patch belongs to a server and nothing else: a
    // player instance reading the same cfg file would come up
    // with a window that never presents
    int hosting = hosting_role();
    if (!g_headlessActive && hosting && CfgGet("BF2042_SERVERWINDOW", v, sizeof(v)) > 0 &&
        v[0] && v[0] != '0')
        use_server_window(v[0] == '1' && v[1] == '\0' ? 0 : 1);
    if (CfgGet("BF2042_HTTPS_PORT", v, sizeof(v)) > 0 && v[0]) {
        unsigned port = 0;
        for (const char *p = v; *p >= '0' && *p <= '9'; p++)
            port = port * 10 + (unsigned)(*p - '0');
        if (port && port < 65536) g_https_to = port;
    }
    if (CfgOn("BF2042_REDIRECT")) {
        CfgGet("BF2042_REDIRECT", v, sizeof(v));
        set_redirect_target(v);
        install_redirect();
    }
    if (InterlockedExchange(&g_replStarted, 1)) return;
    if (CfgOn("BF2042_REPL"))
        CreateThread(NULL, 0, load_repl, NULL, 0, NULL);
}

#include "shim/headless.inc"
#include "shim/native_server.inc"
#include "shim/mods.inc"
#include "shim/thread_slots.inc"

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r) {
    (void)r;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(h);
        stop_near_anticheat(rlog);
        if (become_launcher()) return TRUE;
        pin_server();
        install_thread_slots();
        install_mods();
        install_headless();
        install_native_server();
        install_hooks();
        install_bind();
    }
    return TRUE;
}
