/* ---- the server copy: this exe again, same everything ---- */

static int g_dsIsChild;

/* every outbound Blaze frame passes here: big endian component
   at 2, command at 4. game manager frames are kept in a small
   ring, and a destroyGame the game issues itself flags the tick
   to start over, with the frames before it in the log */
static void DsNoteOutbound(const uint8_t *ptr, uint32_t len) {
    if (!g_dsIsChild || ptr[2] != 0 || ptr[3] != 4) return;
    uint16_t cmd = (uint16_t)((ptr[4] << 8) | ptr[5]);
    int slot = g_dsOutHead % 6;
    g_dsOutRing[slot].cmd = cmd;
    g_dsOutRing[slot].len = (uint16_t)len;
    uint32_t n = len < sizeof g_dsOutRing[slot].body
                 ? len : (uint32_t)sizeof g_dsOutRing[slot].body;
    memcpy(g_dsOutRing[slot].body, ptr, n);
    g_dsOutHead++;
    if (cmd != 2 || g_dsState < DS_PARK) return;
    for (int i = 0; i < 6; i++) {
        int k = (g_dsOutHead + i) % 6;
        if (!g_dsOutRing[k].len) continue;
        char hex[3 * 64 + 1];
        uint32_t m = g_dsOutRing[k].len < 64 ? g_dsOutRing[k].len : 64;
        for (uint32_t j = 0; j < m; j++)
            snprintf(hex + j * 3, 4, "%02x ", g_dsOutRing[k].body[j]);
        PLog("blaze: out cmd 0x%02x len %u: %s", g_dsOutRing[k].cmd,
             g_dsOutRing[k].len, hex);
    }
    InterlockedExchange(&g_dsDestroyed, 1);
}
static volatile DWORD g_dsChildPid;

/* one KEY=VALUE\0 entry appended to a block being built */
static int EnvPut(char *blk, int at, const char *kv) {
    int n = (int)strlen(kv) + 1;
    if (at + n + 1 > 0x8000) return at;
    memcpy(blk + at, kv, n);
    return at + n;
}

/* our variables are dropped, the child's own are added; the
   child can then only ever be the server */
static int EnvHasPrefix(const char *entry, const char *name) {
    size_t n = strlen(name);
    return strncmp(entry, name, n) == 0 && entry[n] == '=';
}

static char *DsChildEnv(void) {
    char *blk = (char *)calloc(1, 0x8000);
    if (!blk) return NULL;
    int at = 0;
    LPCH env = GetEnvironmentStringsA();
    for (const char *e = env; e && *e; e += strlen(e) + 1) {
        if (EnvHasPrefix(e, "BF2042_DEDICATED_BLAZE")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVER_OF")) continue;
        if (EnvHasPrefix(e, "BF2042_REPL_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_ANNOUNCE_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_CAPFILE")) continue;
        if (EnvHasPrefix(e, "BF2042_MULTI")) continue;
        at = EnvPut(blk, at, e);
    }
    if (env) FreeEnvironmentStringsA(env);
    char pid[48];
    snprintf(pid, sizeof pid, "BF2042_SERVER_OF=%lu", GetCurrentProcessId());
    at = EnvPut(blk, at, pid);
    at = EnvPut(blk, at, "BF2042_REPL_PORT=9998");
    at = EnvPut(blk, at, "BF2042_ANNOUNCE_PORT=25198");
    at = EnvPut(blk, at, "BF2042_CAPFILE=server.bin");
    /* the engine's single instance mutex: the shim hides it */
    at = EnvPut(blk, at, "BF2042_MULTI=1");
    blk[at] = 0;
    return blk;
}

/* the process that launched us: EA's Steam proxy. the game's
   shield check reads its parent, so the child gets the same one */
typedef LONG (NTAPI *NtQIP)(HANDLE, ULONG, void *, ULONG, ULONG *);

static DWORD DsParentPid(void) {
    HMODULE nt = GetModuleHandleA("ntdll.dll");
    NtQIP q = nt ? (NtQIP)(void *)GetProcAddress(nt,
                                  "NtQueryInformationProcess") : NULL;
    if (!q) return 0;
    struct { void *r0; void *peb; void *r1[2]; ULONG_PTR pid, ppid; } pbi;
    ULONG got = 0;
    if (q(GetCurrentProcess(), 0, &pbi, sizeof pbi, &got) != 0) return 0;
    return (DWORD)pbi.ppid;
}

/* another player on this machine: the same game with its own
   name and REPL port, and none of the server markers */
static int g_instPort = 9997;

static char *InstanceEnv(const char *name, int port, int tunnel,
                         int announce) {
    char *blk = (char *)calloc(1, 0x8000);
    if (!blk) return NULL;
    int at = 0;
    LPCH env = GetEnvironmentStringsA();
    for (const char *e = env; e && *e; e += strlen(e) + 1) {
        if (EnvHasPrefix(e, "BF2042_DEDICATED_BLAZE")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVER_OF")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVER_NAME")) continue;
        if (EnvHasPrefix(e, "BF2042_GAME_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_REPL_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_ANNOUNCE_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_CAPFILE")) continue;
        if (EnvHasPrefix(e, "BF2042_USERNAME")) continue;
        if (EnvHasPrefix(e, "BF2042_PLAYER")) continue;
        if (EnvHasPrefix(e, "BF2042_CLIENT_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_MULTI")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVER_ONLY")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVERWINDOW")) continue;
        if (EnvHasPrefix(e, "BF2042_NORENDER")) continue;
        at = EnvPut(blk, at, e);
    }
    if (env) FreeEnvironmentStringsA(env);
    char line[160];
    /* off rather than absent: the cfg file beside the DLL would
       otherwise turn this instance into a second server, fighting
       the first for the game port. the environment wins over that
       file, so a player has to say plainly that it is a player */
    at = EnvPut(blk, at, "BF2042_DEDICATED_BLAZE=0");
    at = EnvPut(blk, at, "BF2042_SERVER_ONLY=0");
    at = EnvPut(blk, at, "BF2042_SERVERWINDOW=0");
    at = EnvPut(blk, at, "BF2042_NORENDER=0");
    snprintf(line, sizeof line, "BF2042_USERNAME=%s", name);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_REPL_PORT=%d", port);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_CAPFILE=%s.bin", name);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_CLIENT_PORT=%d", tunnel);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_ANNOUNCE_PORT=%d", announce);
    at = EnvPut(blk, at, line);
    /* the engine's single instance mutex: the shim hides it */
    at = EnvPut(blk, at, "BF2042_MULTI=1");
    blk[at] = 0;
    return blk;
}

/* spawn a carbon copy of this process with the environment given */
static DWORD SpawnWith(char *env, const char *what) {
    char exe[MAX_PATH], cwd[MAX_PATH];
    if (!GetModuleFileNameA(NULL, exe, sizeof exe)) { free(env); return 0; }
    GetCurrentDirectoryA(sizeof cwd, cwd);
    char *cmd = _strdup(GetCommandLineA());

    DWORD ppid = DsParentPid();
    HANDLE parent = ppid ? OpenProcess(PROCESS_CREATE_PROCESS, FALSE, ppid)
                         : NULL;
    SIZE_T asz = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &asz);
    LPPROC_THREAD_ATTRIBUTE_LIST attrs =
        (LPPROC_THREAD_ATTRIBUTE_LIST)calloc(1, asz);
    int haveAttr = 0;
    if (attrs && parent &&
        InitializeProcThreadAttributeList(attrs, 1, 0, &asz) &&
        UpdateProcThreadAttribute(attrs, 0,
                                  PROC_THREAD_ATTRIBUTE_PARENT_PROCESS,
                                  &parent, sizeof parent, NULL, NULL))
        haveAttr = 1;
    PLog("spawn: our parent pid %lu handle %p attr %d", ppid, parent,
         haveAttr);

    STARTUPINFOEXA si;
    PROCESS_INFORMATION pi;
    memset(&si, 0, sizeof si);
    si.StartupInfo.cb = sizeof si;
    si.lpAttributeList = haveAttr ? attrs : NULL;
    memset(&pi, 0, sizeof pi);
    DWORD flags = haveAttr ? EXTENDED_STARTUPINFO_PRESENT : 0;
    BOOL ok = CreateProcessA(exe, cmd, NULL, NULL, FALSE, flags, env, cwd,
                             &si.StartupInfo, &pi);
    DWORD err = ok ? 0 : GetLastError();
    if (haveAttr) DeleteProcThreadAttributeList(attrs);
    free(attrs);
    if (parent) CloseHandle(parent);
    free(env);
    free(cmd);
    if (!ok) {
        PLog("spawn: CreateProcess failed %lu for %s", err, exe);
        return 0;
    }
    DWORD spawned = pi.dwProcessId;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    PLog("spawn: %s pid %lu from %s in %s", what, spawned, exe, cwd);
    return spawned;
}

/* Hosting here means two games on one machine, and a child
   inherits its parent's affinity, so without this they share
   every core and fight for all of them. The server takes the low
   cores it was asked for and this client takes the rest, so
   neither waits on the other. */
static void DsSplitAffinity(DWORD childPid) {
    char want[16];
    int cores = 4;
    if (CfgGet("BF2042_JOBTHREADS", want, sizeof want) > 0 && want[0])
        cores = atoi(want);
    if (cores < 1) return;
    DWORD_PTR mine = 0, system = 0;
    if (!GetProcessAffinityMask(GetCurrentProcess(), &mine, &system)) return;
    if (!system) return;
    int total = 0;
    for (int i = 0; i < 64; i++) if (system & ((DWORD_PTR)1 << i)) total++;
    /* a machine with no room to split keeps them both whole */
    if (total <= cores + 1) {
        PLog("affinity: %d cpus is too few to split, both keep all",
             total);
        return;
    }
    DWORD_PTR low = CoresForServer(system, cores);
    DWORD_PTR high = system & ~low;
    if (!low || !high) return;
    HANDLE child = OpenProcess(PROCESS_SET_INFORMATION |
                               PROCESS_QUERY_INFORMATION, FALSE, childPid);
    if (child) {
        SetProcessAffinityMask(child, low);
        CloseHandle(child);
    }
    SetProcessAffinityMask(GetCurrentProcess(), high);
    PLog("affinity: server %d cpu(s) mask %llx, this client mask %llx",
         cores, (unsigned long long)low, (unsigned long long)high);
}

static int DsSpawnServer(void) {
    char *env = DsChildEnv();
    if (!env) { PLog("spawn: env block alloc failed"); return 0; }
    DWORD pid = SpawnWith(env, "server copy");
    if (pid) {
        g_dsChildPid = pid;
        ExitWatch(pid);
        DsSplitAffinity(pid);
    }
    return pid ? 1 : 0;
}

/* a second player on this machine, logging in under its own name.
   every port it needs is its own: the REPL, the game tunnel the
   SDK binds, and the announcer */
static int g_instTunnel = 3660;
static int g_instAnnounce = 25190;

/* A child inherits the affinity its parent holds, and a server
   pins itself to a few cores, so a player spawned from one comes
   up inside that mask. This hands the machine back. */
static void UnpinProcess(DWORD pid) {
    HANDLE proc = OpenProcess(PROCESS_SET_INFORMATION |
                              PROCESS_QUERY_INFORMATION, FALSE, pid);
    if (!proc) return;
    DWORD_PTR mine = 0, system = 0;
    if (GetProcessAffinityMask(proc, &mine, &system) && system &&
        mine != system) {
        SetProcessAffinityMask(proc, system);
        PLog("spawn: pid %lu unpinned, %llu cpus", pid,
             (unsigned long long)__builtin_popcountll(system));
    }
    CloseHandle(proc);
}

static DWORD SpawnInstance(const char *name, int *port, int *tunnel) {
    char *env = InstanceEnv(name, g_instPort, g_instTunnel, g_instAnnounce);
    if (!env) { PLog("spawninst: env block alloc failed"); return 0; }
    DWORD pid = SpawnWith(env, name);
    if (pid) {
        UnpinProcess(pid);
        *port = g_instPort;
        *tunnel = g_instTunnel;
        g_instPort -= 1;
        g_instTunnel += 1;
        g_instAnnounce += 1;
    }
    return pid;
}

/* A second server: this instance's hosting setup carried over,
   with its own ports so the two never fight for one. The first
   server keeps 9998 and 25198, so later ones count outwards. */
static int g_srvPort = 9996;
static int g_srvAnnounce = 25197;
static int g_srvAdmin = 27281;

static char *ServerInstanceEnv(const char *name) {
    char *blk = (char *)calloc(1, 0x8000);
    if (!blk) return NULL;
    int at = 0;
    LPCH env = GetEnvironmentStringsA();
    for (const char *e = env; e && *e; e += strlen(e) + 1) {
        if (EnvHasPrefix(e, "BF2042_DEDICATED_BLAZE")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVER_OF")) continue;
        if (EnvHasPrefix(e, "BF2042_SERVER_NAME")) continue;
        if (EnvHasPrefix(e, "BF2042_REPL_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_ANNOUNCE_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_ADMIN_PORT")) continue;
        if (EnvHasPrefix(e, "BF2042_CAPFILE")) continue;
        if (EnvHasPrefix(e, "BF2042_USERNAME")) continue;
        if (EnvHasPrefix(e, "BF2042_MULTI")) continue;
        at = EnvPut(blk, at, e);
    }
    if (env) FreeEnvironmentStringsA(env);
    char line[160];
    /* this launch is the server and nothing else, so it spawns
       no copy of its own and writes the server log */
    at = EnvPut(blk, at, "BF2042_SERVER_ONLY=1");
    at = EnvPut(blk, at, "BF2042_DEDICATED_BLAZE=0");
    /* the name is the instance: it claims the identity, names
       the log and is the account this server logs in as */
    snprintf(line, sizeof line, "BF2042_SERVER_NAME=%s", name);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_USERNAME=%s", name);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_REPL_PORT=%d", g_srvPort);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_ANNOUNCE_PORT=%d", g_srvAnnounce);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_ADMIN_PORT=%d", g_srvAdmin);
    at = EnvPut(blk, at, line);
    snprintf(line, sizeof line, "BF2042_CAPFILE=%s.bin", name);
    at = EnvPut(blk, at, line);
    at = EnvPut(blk, at, "BF2042_MULTI=1");
    blk[at] = 0;
    return blk;
}

static DWORD SpawnServerInstance(const char *name, int *port, int *admin) {
    char *env = ServerInstanceEnv(name);
    if (!env) { PLog("spawninst: env block alloc failed"); return 0; }
    DWORD pid = SpawnWith(env, name);
    if (pid) {
        *port = g_srvPort;
        *admin = g_srvAdmin;
        g_srvPort -= 1;
        g_srvAnnounce -= 1;
        g_srvAdmin += 1;
    }
    return pid;
}

static void CmdSpawnInst(Resp *r, const char *line) {
    char kind[16] = {0}, name[64] = {0};
    sscanf(line, "%*s %15s %63s", kind, name);
    /* both inherit this instance's services: the redirect, the
       certificate and the account. what differs is whether the
       hosting setup comes with it */
    int server = !strcmp(kind, "server");
    if (!server && strcmp(kind, "player")) {
        RAppend(r, "usage: spawninst player|server <name>\n"
                   "  player  a normal game on this blaze connection\n"
                   "  server  the same plus this hosting setup\n");
        return;
    }
    if (!name[0]) {
        RAppend(r, "name the instance: spawninst %s <name>\n", kind);
        return;
    }
    if (server) {
        int port = 0, admin = 0;
        DWORD pid = SpawnServerInstance(name, &port, &admin);
        if (!pid) {
            RAppend(r, "spawninst server %s failed, see the log\n", name);
            return;
        }
        RAppend(r, "spawned server %s: pid %lu, REPL on %d, admin on %d\n",
                name, pid, port, admin);
        return;
    }
    int port = 0, tunnel = 0;
    DWORD pid = SpawnInstance(name, &port, &tunnel);
    if (!pid) {
        RAppend(r, "spawninst player %s failed, see the log\n", name);
        return;
    }
    RAppend(r, "spawned player %s: pid %lu, REPL on %d, tunnel port %d\n",
            name, pid, port, tunnel);
}

/* the player copy spawns once its client sits in the menu:
   client state 12 held for five seconds, the same read as
   clientstate, no hook involved */
static DWORD WINAPI DsSpawnThread(LPVOID param) {
    (void)param;
    int held = 0;
    for (int i = 0; i < 6000 && held < 50; i++) {
        Sleep(100);
        RefreshRanges();
        uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
        if (!client || !CanRead((void *)client, 0x100)) { held = 0; continue; }
        if (*(int *)(client + CLIENT_STATE) == 12) held++;
        else held = 0;
    }
    if (held < 50) { PLog("spawn: client never settled in the menu"); return 0; }
    PLog("spawn: client in menu, spawning the server copy");
    DsSpawnServer();
    return 0;
}

/* dedihub [arm|name <n>|spawn]: dedicated Blaze server status */
static void CmdDediHub(Resp *r, const char *line) {
    char arg[16] = {0}, val[64] = {0};
    sscanf(line, "%*s %15s %63s", arg, val);
    if (strcmp(arg, "arm") == 0) {
        CreateThread(NULL, 0, DsArmThread, NULL, 0, NULL);
        RAppend(r, "arming\n");
        return;
    }
    if (strcmp(arg, "name") == 0 && val[0]) {
        lstrcpynA(g_dsName, val, sizeof g_dsName);
        RAppend(r, "name %s\n", g_dsName);
        return;
    }
    if (strcmp(arg, "hub") == 0 && val[0]) {
        g_dsHub = ParseHex(val);
        RAppend(r, "hub %p\n", (void *)g_dsHub);
        return;
    }
    if (strcmp(arg, "go") == 0) {
        g_dsState = g_dsHub ? DS_CONNECT : DS_WAIT_CLIENT;
        RAppend(r, "resumed at %s\n", DS_NAMES[g_dsState]);
        return;
    }
    if (strcmp(arg, "spawn") == 0) {
        int spawned = DsSpawnServer();
        RAppend(r, spawned ? "spawned pid %lu\n" : "spawn failed\n",
                (unsigned long)g_dsChildPid);
        return;
    }
    /* kill and respawn the server copy on its own, so a kicked
       match costs one command rather than a full relaunch */
    if (strcmp(arg, "kill") == 0 || strcmp(arg, "restart") == 0) {
        DWORD pid = g_dsChildPid;
        if (!pid) {
            RAppend(r, "no server copy to kill\n");
            return;
        }
        HANDLE h = OpenProcess(PROCESS_TERMINATE | SYNCHRONIZE, FALSE, pid);
        if (!h) {
            RAppend(r, "OpenProcess %lu failed %lu\n", pid, GetLastError());
            return;
        }
        BOOL ok = TerminateProcess(h, 0);
        if (ok) WaitForSingleObject(h, 10000);
        CloseHandle(h);
        g_dsChildPid = 0;
        RAppend(r, "server copy %lu %s\n", pid,
                ok ? "terminated" : "would not die");
        PLog("dedihub: server copy %lu terminated", pid);
        if (strcmp(arg, "kill") == 0) return;
        Sleep(1500);
        int spawned = DsSpawnServer();
        RAppend(r, spawned ? "respawned pid %lu\n" : "respawn failed\n",
                (unsigned long)g_dsChildPid);
        return;
    }
    RAppend(r, "role %s child pid %lu\n", g_dsIsChild ? "server" : "player",
            (unsigned long)g_dsChildPid);
    int st = g_dsState;
    RAppend(r, "state %d %s tick=%d loginhook=%d\n", st,
            st >= 0 && st <= DS_LIVE ? DS_NAMES[st] : "?", g_tickOn,
            g_dsLoginHooked);
    RAppend(r, "client hub %p server hub %p game %p lasterr %08x name %s\n",
            (void *)g_dsClientHub, (void *)g_dsHub, (void *)g_dsGame,
            g_dsLastErr, g_dsName);
    uint64_t game = g_dsGame;
    if (game && CanRead((void *)game, 0x40))
        RAppend(r, "game state %d\n", *(int *)(game + GAME_STATE));
    if (g_dsLevel[0])
        RAppend(r, "level %s incl %s\n", g_dsLevel, g_dsIncl);
    RAppend(r, "server loader %u\n", DsServerLoadState());
}
