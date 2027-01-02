/* Plays EA's licence wrapper and the game: it puts the game's first bytes in
   place, loads dinput8.dll, then goes to the game's start. Started as
   BF2042.exe it writes down how, and exits with GAME_EXIT_CODE. */
#include <windows.h>
#include <stdio.h>
#include <string.h>

#define RVA_GAME_START 0x12dd1020
#define IMAGE_BYTES (330 * 1024 * 1024)    /* reaches past the start */
#define GAME_RUNS_MS 1500
#define GAME_EXIT_CODE 42

static volatile unsigned char g_image[IMAGE_BYTES];

static const unsigned char GAME_START[] =
    {0x48, 0x8d, 0x64, 0x24, 0xd8, 0x50, 0x51, 0x52, 0x80, 0x3d, 0xd1, 0xff};

static void play_game(void) {
    char port[32] = "", folder[MAX_PATH] = "";
    GetEnvironmentVariableA("EALsxPort", port, sizeof port);
    GetCurrentDirectoryA(sizeof folder, folder);
    FILE *out = fopen("game_ran.txt", "a");
    if (!out) return;
    fprintf(out, "command=%s\nfolder=%s\nport=%s\n", GetCommandLineA(),
            folder, port);
    fclose(out);
    Sleep(GAME_RUNS_MS);
}

int main(void) {
    unsigned char *start =
        (unsigned char *)GetModuleHandleA(NULL) + RVA_GAME_START;
    DWORD old;
    g_image[0] = 1;
    if (!getenv("OTHER_VERSION")) memcpy(start, GAME_START, sizeof GAME_START);
    unsigned char before[sizeof GAME_START];
    memcpy(before, start, sizeof before);
    if (!LoadLibraryA("dinput8.dll")) return 1;
    if (memcmp(before, start, sizeof before)) {
        VirtualProtect(start, sizeof before, PAGE_EXECUTE_READ, &old);
        ((void (*)(void))(void *)start)();
        return 2;    /* the launcher must not come back */
    }
    play_game();
    return GAME_EXIT_CODE;
}
