#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <windows.h>

static void rlog(const char *msg) { puts(msg); }
static int poke(unsigned char *at, const unsigned char *orig,
                const unsigned char *want, int len) {
    if (!memcmp(at, want, len)) return 1;
    if (memcmp(at, orig, len)) return 0;
    memcpy(at, want, len);
    return 1;
}
#include "../shim/thread_slots.inc"

int main(void) {
    unsigned char *base = VirtualAlloc(NULL, 0xb200000, MEM_RESERVE,
                                       PAGE_NOACCESS);
    assert(base);
    unsigned char *size = base + RVA_SLOTS_SIZE;
    unsigned char *clear = base + RVA_SLOTS_CLEAR;
    assert(VirtualAlloc(size, 6, MEM_COMMIT, PAGE_EXECUTE_READWRITE));
    assert(VirtualAlloc(clear, 6, MEM_COMMIT, PAGE_EXECUTE_READWRITE));

    /* another build is left alone, one half included */
    memcpy(size, "\xb8\x40\x10\x04\x00\xc3", 6);
    assert(!ThreadSlotsApply(base));
    assert(!memcmp(size, "\xb8\x40\x10\x04\x00\xc3", 6));

    memcpy(clear, "\x41\xb8\x10\x00\x00\x00", 6);
    assert(((uint32_t (*)(void))size)() == SLOT_SIZE * 16);
    assert(ThreadSlotsApply(base));
    assert(((uint32_t (*)(void))size)() == SLOT_SIZE * 128);
    assert(!memcmp(clear, "\x41\xb8\x80\x00\x00\x00", 6));
    /* this small program has no such places to look at */
    install_thread_slots();
    puts("thread slot checks passed");
    return 0;
}
