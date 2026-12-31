/* Reads the files named on the command line and prints what is in each.
   Other first words: "threads" opens a file from many threads, "write"
   writes to it, "exists" asks after it, "find" looks
   for it in its folder as the game does and prints its size, "check" prints the bytes of the
   game's answer to a table's signature. */
#include <windows.h>
#include <dinput.h>
#include <stdio.h>
#include <string.h>

#define THREADS 16
#define OPENS 500

/* dinput8.dll looks at fixed places in the game, so be as large */
static volatile char g_image[0x3200000] = {1};

#define RVA_TABLE_SIGNED 0x2ed6233

static const char *g_path;
static volatile LONG g_wrong;

static void read_first_line(const char *path, char *out, DWORD max) {
    DWORD got = 0;
    HANDLE f = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL,
                           OPEN_EXISTING, 0, NULL);
    if (f != INVALID_HANDLE_VALUE) {
        ReadFile(f, out, max - 1, &got, NULL);
        CloseHandle(f);
    }
    out[got] = 0;
}

static DWORD WINAPI open_often(void *unused) {
    (void)unused;
    for (int i = 0; i < OPENS; i++) {
        char text[64];
        read_first_line(g_path, text, sizeof text);
        if (strcmp(text, "modded")) InterlockedIncrement(&g_wrong);
    }
    return 0;
}

int main(int argc, char **argv) {
    /* keeps dinput8.dll among the imports, as the game does */
    g_image[0] = 0;
    if (argc > 99) DirectInput8Create(NULL, 0, NULL, NULL, NULL);
    if (argc == 3 && !strcmp(argv[1], "threads")) {
        HANDLE all[THREADS];
        g_path = argv[2];
        for (int i = 0; i < THREADS; i++)
            all[i] = CreateThread(NULL, 0, open_often, NULL, 0, NULL);
        WaitForMultipleObjects(THREADS, all, TRUE, INFINITE);
        printf("wrong %ld of %d\n", g_wrong, THREADS * OPENS);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "write")) {
        HANDLE f = CreateFileA(argv[2], GENERIC_WRITE, 0, NULL, OPEN_EXISTING, 0, NULL);
        DWORD n;
        WriteFile(f, "written", 7, &n, NULL);
        CloseHandle(f);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "exists")) {
        WIN32_FILE_ATTRIBUTE_DATA facts;
        int simple = GetFileAttributesA(argv[2]) != INVALID_FILE_ATTRIBUTES;
        int full = GetFileAttributesExA(argv[2], GetFileExInfoStandard, &facts);
        printf("%d %d\n", simple, full != 0);
        return 0;
    }
    if (argc == 3 && !strcmp(argv[1], "find")) {
        WIN32_FIND_DATAA facts;
        HANDLE f = FindFirstFileA(argv[2], &facts);
        int count = 0;
        if (f != INVALID_HANDLE_VALUE) {
            do count++; while (FindNextFileA(f, &facts));
            FindClose(f);
        }
        printf("%d found, last %lu bytes\n", count,
               count ? facts.nFileSizeLow : 0);
        return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "check")) {
        unsigned char *at =
            (unsigned char *)GetModuleHandleA(NULL) + RVA_TABLE_SIGNED;
        printf("%02x%02x%02x%02x\n", at[0], at[1], at[2], at[3]);
        return 0;
    }
    for (int i = 1; i < argc; i++) {
        char text[64];
        read_first_line(argv[i], text, sizeof text);
        printf("%s\n", text);
    }
    return 0;
}
