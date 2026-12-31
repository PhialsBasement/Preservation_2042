/* Settings, from the environment or from a file beside the DLL.
   Steam has %command% to set variables per launch. The EA App and
   Epic have nothing of the kind, so every setting can also be
   written in bf2042.cfg next to these DLLs:

       # lines starting with # or ; are ignored
       BF2042_REPL=1
       BF2042_REDIRECT=192.168.50.225

   The environment wins where it is set, so an existing launch line
   keeps working and the file only fills the gaps. */
#ifndef BF2042_CFG_H
#define BF2042_CFG_H

#include <windows.h>
#include <string.h>

#define CFG_FILE "bf2042.cfg"
#define CFG_MAX 8192

static int CfgSameKey(const char *line, const char *name, size_t len) {
    for (size_t i = 0; i < len; i++) {
        char a = line[i], b = name[i];
        if (a >= 'a' && a <= 'z') a -= 32;
        if (b >= 'a' && b <= 'z') b -= 32;
        if (a != b) return 0;
    }
    return 1;
}

static int CfgPath(char *out, DWORD max, const void *anchor) {
    HMODULE self = NULL;
    if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                           GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                           (LPCSTR)anchor, &self) == 0)
        return 0;
    DWORD len = GetModuleFileNameA(self, out, max);
    if (len == 0 || len >= max) return 0;
    while (len > 0 && out[len - 1] != '\\' && out[len - 1] != '/') len--;
    if (len + sizeof(CFG_FILE) >= max) return 0;
    memcpy(out + len, CFG_FILE, sizeof(CFG_FILE));
    return 1;
}

/* the value of one setting, empty when it is set nowhere.
   the file is read per call, which costs nothing at the dozen
   startup reads and keeps this free of shared state */
static DWORD CfgGet(const char *name, char *out, DWORD max) {
    DWORD n = GetEnvironmentVariableA(name, out, max);
    if (n > 0 && n < max) return n;
    if (max) out[0] = 0;

    char path[MAX_PATH];
    if (CfgPath(path, MAX_PATH, (const void *)&CfgGet) == 0) return 0;
    HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return 0;
    char text[CFG_MAX];
    DWORD got = 0;
    BOOL read = ReadFile(file, text, CFG_MAX - 1, &got, NULL);
    CloseHandle(file);
    if (read == FALSE || got == 0) return 0;
    text[got] = 0;

    size_t want = strlen(name);
    char *line = text;
    while (line && *line) {
        char *end = strpbrk(line, "\r\n");
        if (end) *end++ = 0;
        while (*line == ' ' || *line == '\t') line++;
        char *eq = (*line && *line != '#' && *line != ';')
                   ? strchr(line, '=') : NULL;
        if (eq) {
            char *stop = eq;
            while (stop > line && (stop[-1] == ' ' || stop[-1] == '\t'))
                stop--;
            if ((size_t)(stop - line) == want &&
                CfgSameKey(line, name, want)) {
                char *value = eq + 1;
                while (*value == ' ' || *value == '\t') value++;
                DWORD size = (DWORD)strlen(value);
                while (size > 0 && (value[size - 1] == ' ' ||
                                    value[size - 1] == '\t'))
                    size--;
                if (size >= max) size = max ? max - 1 : 0;
                memcpy(out, value, size);
                out[size] = 0;
                return size;
            }
        }
        line = end;
        while (line && (*line == '\r' || *line == '\n')) line++;
    }
    return 0;
}

/* a switch is on when it is set to something other than 0, no,
   off or false. testing presence alone made BF2042_REDIRECT=0
   read as on, which is the opposite of what it says */
static inline int CfgOn(const char *name) {
    char v[16] = {0};
    if (CfgGet(name, v, sizeof v) == 0) return 0;
    if (v[0] == 0) return 0;
    if (v[0] == '0' && v[1] == 0) return 0;
    if (v[0] == 'n' || v[0] == 'N') return 0;
    if (v[0] == 'f' || v[0] == 'F') return 0;
    if ((v[0] == 'o' || v[0] == 'O') &&
        (v[1] == 'f' || v[1] == 'F')) return 0;
    return 1;
}

#endif
