static void CmdHookInfo(Resp *r) {
    if (g_nhooks == 0) { RAppend(r, "not hooked\n"); return; }
    for (int k = 0; k < g_nhooks; k++) {
        uint8_t *stub = g_hooks[k].stub;
        uint64_t cnt = *(uint64_t *)(stub + HK_COUNT);
        uint64_t ra  = *(uint64_t *)(stub + HK_RET);
        RAppend(r, "slot %d  hook %p  calls=%llu  caller=%p\n",
                k, (void *)g_hooks[k].addr,
                (unsigned long long)cnt, (void *)ra);
        for (int i = 0; i < 16; i++) {
            uint64_t v = *(uint64_t *)(stub + HK_REGS[i].slot);
            RAppend(r, "  %s = %018p\n", HK_NAMES[i], (void *)v);
        }
    }
}

static void CmdUnhook(Resp *r) {
    if (g_nhooks == 0) { RAppend(r, "not hooked\n"); return; }
    DWORD old;
    for (int k = 0; k < g_nhooks; k++) {
        void *a = (void *)g_hooks[k].addr;
        int n = g_hooks[k].len;
        VirtualProtect(a, n, PAGE_EXECUTE_READWRITE, &old);
        memcpy(a, g_hooks[k].orig, n);
        VirtualProtect(a, n, old, &old);
        FlushInstructionCache(GetCurrentProcess(), a, n);
    }
    RAppend(r, "unhooked %d\n", g_nhooks);
    g_nhooks = 0;
}
