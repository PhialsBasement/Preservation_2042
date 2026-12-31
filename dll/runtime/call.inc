/* call any function on the game thread with chosen args,
   so a value can be tossed at a site and the result read */
typedef uint64_t (__attribute__((ms_abi)) *CallFn)(
    uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);

static uint64_t g_callFn, g_callArg[6], g_callRet;
static int g_callDone, g_callInline;

static void CallJob(void) {
    g_callRet = ((CallFn)g_callFn)(g_callArg[0], g_callArg[1],
                                   g_callArg[2], g_callArg[3],
                                   g_callArg[4], g_callArg[5]);
    g_callDone = 1;
}

static void CmdCall(Resp *r, const char *line) {
    char as[32]={0}, a[6][32]={{0}};
    sscanf(line, "%*s %31s %31s %31s %31s %31s %31s %31s",
           as, a[0], a[1], a[2], a[3], a[4], a[5]);
    if (!as[0]) {
        RAppend(r, "usage: call <addr> [rcx rdx r8 r9 s5 s6]\n");
        return;
    }
    g_callFn = ParseAddr(as);
    if (!CanRead((void *)g_callFn, 1)) {
        RAppend(r, "cannot read %p\n", (void *)g_callFn);
        return;
    }
    for (int i = 0; i < 6; i++)
        g_callArg[i] = a[i][0] ? ParseAddr(a[i]) : 0;
    g_callDone = 0;
    g_callRet = 0;
    /* inline runs on the repl thread, for read only calls
       where waiting on a game frame is the only obstacle */
    if (g_callInline) {
        CallJob();
        RAppend(r, "call %p -> rax %llx (inline)\n", (void *)g_callFn,
                (unsigned long long)g_callRet);
        return;
    }
    if (!RunOnGameThread(r, CallJob, 5000)) return;
    RAppend(r, "call %p -> rax %llx (done=%d)\n", (void *)g_callFn,
            (unsigned long long)g_callRet, g_callDone);
}
