/* ---- Blaze TDF schema dump ---- */

static void TdfTagName(uint32_t word, char *out) {
    uint32_t t = word >> 8;
    int n = 0;
    for (int sh = 18; sh >= 0; sh -= 6) {
        int c = (t >> sh) & 0x3f;
        if (c) out[n++] = (char)(c + 0x20);
    }
    out[n] = 0;
}

static int TdfStr(uint64_t p, char *out, int max) {
    if (p == 0) return 0;
    if (CanRead((void *)p, 2) == 0) return 0;
    const unsigned char *s = (const unsigned char *)p;
    int i = 0;
    while (i < max - 1 && CanRead(s + i, 1) && s[i]) {
        if (s[i] < 0x20 || s[i] > 0x7e) return 0;
        out[i] = (char)s[i];
        i++;
    }
    out[i] = 0;
    return i >= 2;
}

static void TdfTypeName(uint64_t tp, char *out, int max) {
    out[0] = '-'; out[1] = 0;
    if (tp == 0) return;
    if (CanRead((void *)tp, 0x18) == 0) return;
    TdfStr(SafeReadPtr((void *)(tp + 8)), out, max);
}

static void CmdTdfDump(Resp *r, const char *line) {
    char ns[256] = {0};
    sscanf(line, "%*s %255s", ns);
    if (!ns[0]) strcpy(ns, "blaze_tdf_schema.txt");
    Section *sec = NULL;
    for (int i = 0; i < g_nsections; i++)
        if (strcmp(g_sections[i].name, ".tls") == 0) sec = &g_sections[i];
    if (!sec) { RAppend(r, "no .tls section\n"); return; }
    FILE *f = fopen(ns, "wb");
    if (!f) { RAppend(r, "open failed\n"); return; }

    char nm[256], sn[256], tn[256], tag[8];
    int nclass = 0, nmem = 0, nenum = 0, nval = 0;
    int nunion = 0, nbits = 0;
    uint8_t *base = sec->base;
    size_t sz = sec->size;

    for (size_t off = 0; off + 0x50 <= sz; off += 8) {
        uint8_t *p = base + off;
        if (!CanRead(p, 0x50)) continue;
        uint32_t mark = *(uint32_t *)p;

        if (mark == 0x0b || mark == 0x0a) {
            uint64_t np  = SafeReadPtr(p + 0x08);
            uint64_t sp  = SafeReadPtr(p + 0x10);
            uint64_t mp  = SafeReadPtr(p + 0x30);
            uint64_t cnt = SafeReadPtr(p + 0x38);
            uint32_t tid = *(uint32_t *)(p + 0x40);
            if (TdfStr(np, nm, sizeof(nm)) == 0) continue;
            if (TdfStr(sp, sn, sizeof(sn)) == 0) continue;
            if (cnt > 512) continue;
            if (cnt && CanRead((void *)mp, (size_t)cnt * 48) == 0) continue;
            fprintf(f, "%s 0x%08x %s members=%llu\n",
                    mark == 0x0a ? "UNION" : "CLASS",
                    tid, nm, (unsigned long long)cnt);
            if (mark == 0x0a) nunion++; else nclass++;
            for (uint64_t k = 0; k < cnt; k++) {
                uint8_t *m = (uint8_t *)mp + k * 48;
                uint64_t tp  = SafeReadPtr(m + 0x00);
                uint64_t mnp = SafeReadPtr(m + 0x08);
                uint32_t tw  = *(uint32_t *)(m + 0x20);
                uint64_t mo  = SafeReadPtr(m + 0x28);
                TdfTagName(tw, tag);
                if (TdfStr(mnp, sn, sizeof(sn)) == 0) strcpy(sn, "?");
                TdfTypeName(tp, tn, sizeof(tn));
                fprintf(f, "  %-4s %-40s off=0x%llx type=%s\n",
                        tag, sn, (unsigned long long)mo, tn);
                nmem++;
            }
        }
        else if (mark == 0x05) {
            uint64_t np  = SafeReadPtr(p + 0x08);
            uint64_t vp  = SafeReadPtr(p + 0x20);
            uint64_t cnt = SafeReadPtr(p + 0x28);
            if (TdfStr(np, nm, sizeof(nm)) == 0) continue;
            if (cnt == 0 || cnt > 512) continue;
            if (CanRead((void *)vp, (size_t)cnt * 32) == 0) continue;
            uint32_t tid = 0;
            if (off >= 0x10 && CanRead(p - 0x10, 4))
                tid = *(uint32_t *)(p - 0x10);
            fprintf(f, "ENUM 0x%08x %s values=%llu\n",
                    tid, nm, (unsigned long long)cnt);
            nenum++;
            for (uint64_t k = 0; k < cnt; k++) {
                uint8_t *e = (uint8_t *)vp + k * 32;
                uint64_t enp = SafeReadPtr(e + 0x10);
                uint64_t ev  = SafeReadPtr(e + 0x18);
                if (TdfStr(enp, sn, sizeof(sn)) == 0) continue;
                fprintf(f, "  %-40s = %lld\n", sn, (long long)ev);
                nval++;
            }
        }
        else if (mark == 0x08) {
            uint64_t np = SafeReadPtr(p + 0x08);
            uint64_t sp = SafeReadPtr(p + 0x10);
            if (TdfStr(np, nm, sizeof(nm)) == 0) continue;
            if (TdfStr(sp, sn, sizeof(sn)) == 0) continue;
            uint32_t tid = 0;
            if (off >= 8 && CanRead(p - 8, 4)) tid = *(uint32_t *)(p - 8);
            fprintf(f, "BITFIELD 0x%08x %s\n", tid, nm);
            nbits++;
        }
    }
    fclose(f);
    RAppend(r, "wrote %s: %d classes, %d unions, %d bitfields, "
               "%d members, %d enums, %d values\n",
            ns, nclass, nunion, nbits, nmem, nenum, nval);
}
