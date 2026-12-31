/* find call/jmp rel32 sites targeting an address */
static void CmdXCall(Resp *r, const char *addrStr) {
    uint8_t *target = (uint8_t *)ParseAddr(addrStr);
    RAppend(r, "scanning for call/jmp rel32 to %p...\n", target);
    int found = 0;
    for (int s = 0; s < g_nsections; s++) {
        uint32_t ch = g_sections[s].chars;
        if (!(ch & IMAGE_SCN_MEM_EXECUTE) &&
            !(ch & IMAGE_SCN_CNT_CODE)) continue;
        uint8_t *base = g_sections[s].base;
        size_t sz = g_sections[s].size;
        if (sz < 5) continue;
        for (size_t i = 0; i <= sz - 5; i++) {
            uint8_t op = base[i];
            if (op != 0xE8 && op != 0xE9) continue;
            int32_t rel;
            memcpy(&rel, base + i + 1, 4);
            if (base + i + 5 + rel != target) continue;
            RAppend(r, "  %s at %p (%.8s+0x%zx)\n",
                    op == 0xE8 ? "call" : "jmp ",
                    base + i, g_sections[s].name, i);
            found++;
            if (found >= 40) goto done_xc;
        }
    }
done_xc:
    RAppend(r, "found %d\n", found);
}

/* resolve an export: sym <module> <name> */
static void CmdSym(Resp *r, const char *line) {
    char ms[128] = {0}, ns[128] = {0};
    sscanf(line, "%*s %127s %127s", ms, ns);
    if (!ms[0] || !ns[0]) {
        RAppend(r, "usage: sym <module> <export>\n");
        return;
    }
    HMODULE m = GetModuleHandleA(ms);
    if (!m) { RAppend(r, "module %s not loaded\n", ms); return; }
    FARPROC p = GetProcAddress(m, ns);
    if (!p) { RAppend(r, "export %s not found in %s\n", ns, ms); return; }
    RAppend(r, "%s!%s = %p  (base %p)\n", ms, ns, (void *)p, (void *)m);
}
