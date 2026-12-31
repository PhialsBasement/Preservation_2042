/* cap [dir]: the busy directions fill the response buffer and
   push the interesting records past the truncation point, so
   allow asking for one direction and print those whole */
static void CmdCap(Resp *r, const char *line) {
    char ds[16] = {0};
    sscanf(line, "%*s %15s", ds);
    int want = ds[0] ? (int)strtol(ds, NULL, 10) : -1;
    EnterCriticalSection(&g_capCs);
    int total = g_capLen;
    RAppend(r, "capture: %d bytes%s\n", total,
            want >= 0 ? " (filtered)" : "");
    int i = 0, rec = 0, shown = 0;
    while (i + 12 <= total) {
        uint8_t dir = g_cap[i], type = g_cap[i+1];
        int len = g_cap[i+2] | (g_cap[i+3] << 8);
        uint64_t conn;
        memcpy(&conn, g_cap + i + 4, 8);
        if (i + 12 + len > total) break;
        if (want < 0 || dir == want) {
            RAppend(r, "#%d dir=%d type=0x%02x conn=%llx len=%d\n",
                    rec, dir, type, (unsigned long long)conn, len);
            /* a filtered read is for the bytes, so print all */
            int show = want >= 0 ? len : (len < 64 ? len : 64);
            for (int j = 0; j < show; j++) {
                if ((j & 15) == 0) RAppend(r, "\n  +%03x  ", j);
                RAppend(r, "%02x ", g_cap[i+12+j]);
            }
            RAppend(r, "\n");
            shown++;
        }
        i += 12 + len; rec++;
        if (r->len > r->cap - 4096) {
            RAppend(r, "(truncated, use capsave)\n");
            break;
        }
    }
    RAppend(r, "%d records, %d shown\n", rec, shown);
    LeaveCriticalSection(&g_capCs);
}

static void CmdCapSave(Resp *r, const char *line) {
    char ns[256] = {0};
    sscanf(line, "%*s %255s", ns);
    if (!ns[0]) { RAppend(r, "usage: capsave <file>\n"); return; }
    EnterCriticalSection(&g_capCs);
    FILE *f = fopen(ns, "wb");
    if (f) {
        fwrite(g_cap, 1, g_capLen, f);
        fclose(f);
        RAppend(r, "wrote %d bytes to %s\n", g_capLen, ns);
    } else {
        RAppend(r, "open failed\n");
    }
    LeaveCriticalSection(&g_capCs);
}

static void CmdCapClear(Resp *r) {
    EnterCriticalSection(&g_capCs);
    g_capLen = 0;
    LeaveCriticalSection(&g_capCs);
    RAppend(r, "cleared\n");
}

static void CmdCapStop(Resp *r) {
    g_capRun = 0;
    Sleep(500);
    if (g_capOut) {
        int len = g_capLen;
        if (len > g_capFlushed)
            fwrite(g_cap + g_capFlushed, 1, len - g_capFlushed, g_capOut);
        fflush(g_capOut);
        fclose(g_capOut);
        g_capOut = NULL;
        g_capFlushed = len;
        RAppend(r, "capture stopped, %d bytes on disk\n", len);
    } else {
        RAppend(r, "not streaming\n");
    }
}

static void CmdCapStat(Resp *r) {
    RAppend(r, "streaming=%d buffered=%d flushed=%d hooks=%d\n",
            g_capRun, g_capLen, g_capFlushed, g_nhooks);
}
