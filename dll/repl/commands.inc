/* The command table drives both dispatch and help. Handler adapters keep
 * parsing out of the TCP loop and retain the existing wire command names.
 */
typedef void (*CommandFn)(Resp *, const char *);
typedef struct { const char *name, *usage; CommandFn run; } Command;

static const char *CommandArgs(const char *line) {
    while (*line && !isspace((unsigned char)*line)) line++;
    while (isspace((unsigned char)*line)) line++;
    return line;
}

static int ReadArgs(Resp *r, const char *line, uint8_t **address,
                    int *length, int fallback, int maximum) {
    char a[64], n[64], extra[2];
    int count = sscanf(CommandArgs(line), "%63s %63s %1s", a, n, extra);
    char *end;
    if (count < 1 || count > 2) goto bad;
    errno = 0;
    strtoull(a, &end, 16);
    if (a[0] == '-' || *end || errno) goto bad;
    *address = (uint8_t *)ParseAddr(a);
    *length = fallback;
    if (count == 2) {
        errno = 0;
        unsigned long long value = strtoull(n, &end, 16);
        if (n[0] == '-' || *end || errno || !value || value > INT_MAX) goto bad;
        *length = value > (unsigned)maximum ? maximum : (int)value;
    }
    if (*length <= 0) goto bad;
    return 1;
bad:
    RAppend(r, "usage: %.*s <hexaddr> [positive hexlen]\n",
            (int)(CommandArgs(line) - line), line);
    return 0;
}

static void Run_scan(Resp *r, const char *line) { CmdScan(r, CommandArgs(line)); }
static void Run_read(Resp *r, const char *line) {
    uint8_t *address; int length;
    if (ReadArgs(r, line, &address, &length, 128, 4096)) CmdRead(r, address, length);
}
static void Run_dis(Resp *r, const char *line) {
    uint8_t *address; int length;
    if (ReadArgs(r, line, &address, &length, 64, 512)) CmdDis(r, address, length);
}
static void Run_strings(Resp *r, const char *line) {
    uint8_t *address; int length;
    if (ReadArgs(r, line, &address, &length, 0, 0x1000000)) CmdStrings(r, address, length);
}
static void Run_calli(Resp *r, const char *line) {
    g_callInline = 1; CmdCall(r, line); g_callInline = 0;
}
static void Run_caplog(Resp *r, const char *line) {
    const char *arg = CommandArgs(line);
    if (*arg && strcmp(arg, "on") && strcmp(arg, "off")) {
        RAppend(r, "usage: caplog [on|off]\n"); return;
    }
    g_capLog = strcmp(arg, "off") != 0;
    RAppend(r, "regcap hits %s logged\n", g_capLog ? "are" : "no longer");
}
static void Run_threads(Resp *r, const char *line) {
    (void)line;
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    if (snap == INVALID_HANDLE_VALUE) { RAppend(r, "thread snapshot failed\n"); return; }
    THREADENTRY32 entry = {0}; entry.dwSize = sizeof entry;
    for (BOOL ok = Thread32First(snap, &entry); ok; ok = Thread32Next(snap, &entry))
        if (entry.th32OwnerProcessID == GetCurrentProcessId())
            RAppend(r, "thread %lu priority %ld%s\n", entry.th32ThreadID,
                    entry.tpBasePri, entry.th32ThreadID == GetCurrentThreadId() ? " (REPL)" : "");
    CloseHandle(snap);
}
static void Run_base(Resp *r, const char *line) { (void)line; CmdBase(r); }
static void Run_sections(Resp *r, const char *line) { (void)line; CmdSections(r); }
static void Run_modules(Resp *r, const char *line) { (void)line; CmdModules(r); }
static void Run_scanr(Resp *r, const char *line) { CmdScanR(r, line); }
static void Run_scanhex(Resp *r, const char *line) { CmdScanHex(r, CommandArgs(line)); }
static void Run_scanhexr(Resp *r, const char *line) { CmdScanHexR(r, line); }
static void Run_patch(Resp *r, const char *line) { CmdPatch(r, line); }
static void Run_unpatch(Resp *r, const char *line) { (void)line; CmdUnpatch(r); }
static void Run_xref(Resp *r, const char *line) { CmdXref(r, CommandArgs(line)); }
static void Run_sym(Resp *r, const char *line) { CmdSym(r, line); }
static void Run_hook(Resp *r, const char *line) { CmdHook(r, line); }
static void Run_caphook(Resp *r, const char *line) { CmdCapHook(r, line); }
static void Run_stackcap(Resp *r, const char *line) { CmdStackCap(r, line); }
static void Run_regcap(Resp *r, const char *line) { CmdRegCap(r, line); }
static void Run_cap(Resp *r, const char *line) { CmdCap(r, line); }
static void Run_capsave(Resp *r, const char *line) { CmdCapSave(r, line); }
static void Run_capclear(Resp *r, const char *line) { (void)line; CmdCapClear(r); }
static void Run_capstop(Resp *r, const char *line) { (void)line; CmdCapStop(r); }
static void Run_capstat(Resp *r, const char *line) { (void)line; CmdCapStat(r); }
static void Run_hookinfo(Resp *r, const char *line) { (void)line; CmdHookInfo(r); }
static void Run_unhook(Resp *r, const char *line) { (void)line; CmdUnhook(r); }
static void Run_xcall(Resp *r, const char *line) { CmdXCall(r, CommandArgs(line)); }
static void Run_tdfdump(Resp *r, const char *line) { CmdTdfDump(r, line); }
static void Run_hwbp(Resp *r, const char *line) { CmdHwBp(r, line); }
static void Run_hwchain(Resp *r, const char *line) { CmdHwChain(r, line); }
static void Run_alloc(Resp *r, const char *line) { CmdAlloc(r, line); }
static void Run_memcap(Resp *r, const char *line) { CmdMemCap(r, line); }
static void Run_findvt(Resp *r, const char *line) { CmdFindVt(r, line); }
static void Run_readstr(Resp *r, const char *line) { CmdReadStr(r, (uint8_t *)ParseAddr(CommandArgs(line))); }

static const Command DEBUG_COMMANDS[] = {
    { "base", "base", Run_base },
    { "sections", "sections", Run_sections },
    { "modules", "modules", Run_modules },
    { "scanr", "scanr <addr> <len> <string>", Run_scanr },
    { "scanhex", "scanhex <hexbytes>", Run_scanhex },
    { "scanhexr", "scanhexr <addr> <len> <hexbytes>", Run_scanhexr },
    { "patch", "patch <addr> <hexbytes>", Run_patch },
    { "unpatch", "unpatch", Run_unpatch },
    { "xref", "xref <addr>", Run_xref },
    { "sym", "sym <module> <export>", Run_sym },
    { "hook", "hook <addr> <stolen> [rdx_filter]", Run_hook },
    { "caphook", "caphook <addr> <stolen> [ptrReg lenReg typeReg connReg dir]", Run_caphook },
    { "stackcap", "stackcap <addr> <stolen> [hexbytes]", Run_stackcap },
    { "regcap", "regcap <addr> <stolen> [id]", Run_regcap },
    { "cap", "cap [decimal direction]", Run_cap },
    { "capsave", "capsave <file>", Run_capsave },
    { "capclear", "capclear", Run_capclear },
    { "capstop", "capstop", Run_capstop },
    { "capstat", "capstat", Run_capstat },
    { "hookinfo", "hookinfo", Run_hookinfo },
    { "unhook", "unhook", Run_unhook },
    { "xcall", "xcall <addr>", Run_xcall },
    { "tdfdump", "tdfdump [file]", Run_tdfdump },
    { "hwbp", "hwbp [<addr> [len]|info|off]", Run_hwbp },
    { "hwchain", "hwchain <base> <off1> [off2..off6] <len>", Run_hwchain },
    { "alloc", "alloc [hexsize]", Run_alloc },
    { "memcap", "memcap <addr> <stolen> <reg> [hexbytes]", Run_memcap },
    { "findvt", "findvt <vtable> [max]", Run_findvt },
    { "scan", "scan <string>", Run_scan },
    { "read", "read <addr> [hexlen]", Run_read },
    { "dis", "dis <addr> [hexlen]", Run_dis },
    { "strings", "strings <addr> <hexlen>", Run_strings },
    { "calli", "calli <addr> [rcx rdx r8 r9 s5 s6]", Run_calli },
    { "caplog", "caplog [on|off]", Run_caplog },
    { "readstr", "readstr <addr>", Run_readstr },
    { "threads", "threads", Run_threads },
};
#include "../runtime/commands.inc"
#define ARRAY_COUNT(a) (sizeof(a) / sizeof((a)[0]))

static void HelpTable(Resp *r, const Command *table, size_t count) {
    for (size_t i = 0; i < count; i++) RAppend(r, "  %s\n", table[i].usage);
}

static int DispatchTable(const char *line, Resp *r, const Command *table,
                          size_t count, int enabled) {
    size_t n = strcspn(line, " \t");
    for (size_t i = 0; i < count; i++) {
        if (strlen(table[i].name) != n || strncmp(line, table[i].name, n)) continue;
        if (!enabled) RAppend(r, "game runtime disabled; set BF2042_RUNTIME=1 and restart\n");
        else table[i].run(r, line);
        return 1;
    }
    return 0;
}

static void Dispatch(const char *line, Resp *r) {
    while (isspace((unsigned char)*line)) line++;
    if (!*line) return;
    if (!strcmp(line, "help") || !strcmp(line, "help runtime")) {
        RAppend(r, "BF2042 debugger REPL (addresses and lengths are hex)\n");
        HelpTable(r, DEBUG_COMMANDS, ARRAY_COUNT(DEBUG_COMMANDS));
        RAppend(r, "  help [runtime]\n  quit / exit\n");
        RAppend(r, "dis returns raw bytes; hook capture observes execution without stopping it.\n");
        if (g_runtimeEnabled || !strcmp(line, "help runtime")) {
            RAppend(r, "Game runtime commands (%s):\n", g_runtimeEnabled ? "enabled" : "disabled");
            HelpTable(r, RUNTIME_COMMANDS, ARRAY_COUNT(RUNTIME_COMMANDS));
        }
        return;
    }
    RefreshRanges();
    /* Automatic runtime hooks share this engine with debugger commands. */
    size_t n = strcspn(line, " \t");
    int hookCommand = (n == 4 && !strncmp(line, "hook", n)) ||
        (n == 7 && !strncmp(line, "caphook", n)) ||
        (n == 8 && !strncmp(line, "stackcap", n)) ||
        (n == 6 && (!strncmp(line, "regcap", n) || !strncmp(line, "memcap", n))) ||
        (n == 8 && !strncmp(line, "hookinfo", n)) ||
        (n == 6 && !strncmp(line, "unhook", n));
    if (hookCommand) AcquireSRWLockExclusive(&g_hkLock);
    int found = DispatchTable(line, r, DEBUG_COMMANDS, ARRAY_COUNT(DEBUG_COMMANDS), 1);
    if (hookCommand) ReleaseSRWLockExclusive(&g_hkLock);
    if (!found) found = DispatchTable(line, r, RUNTIME_COMMANDS,
                                     ARRAY_COUNT(RUNTIME_COMMANDS), g_runtimeEnabled);
    if (!found) RAppend(r, "unknown command: %.*s (try 'help')\n", (int)n, line);
}
