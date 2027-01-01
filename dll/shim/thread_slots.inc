/* Physics gives every thread that runs it a slot of its own, out
 * of one block with room for 16, and never checks for more. On a
 * CPU with over 16 threads the next slot lies outside the block. */
#define RVA_SLOTS_SIZE  0x123caf0   /* mov eax, size ; ret */
#define RVA_SLOTS_CLEAR 0xb10bca2   /* mov r8d, slots */
#define SLOT_SIZE  0x4104
#define SLOTS_GAME 16
#define SLOTS_WANT 128

static int ThreadSlotsApply(unsigned char *base) {
    unsigned char size_orig[6] = {0xb8, 0, 0, 0, 0, 0xc3}, size_want[6];
    unsigned char clear_orig[6] = {0x41, 0xb8}, clear_want[6];
    uint32_t size = SLOT_SIZE * SLOTS_GAME, count = SLOTS_GAME;
    memcpy(size_orig + 1, &size, 4);
    memcpy(clear_orig + 2, &count, 4);
    memcpy(size_want, size_orig, 6);
    memcpy(clear_want, clear_orig, 6);
    size = SLOT_SIZE * SLOTS_WANT;
    count = SLOTS_WANT;
    memcpy(size_want + 1, &size, 4);
    memcpy(clear_want + 2, &count, 4);
    /* clearing more than there is would be worse than the bug,
     * so the larger block has to be in place first */
    return !memcmp(base + RVA_SLOTS_CLEAR, clear_orig, 6) &&
           poke(base + RVA_SLOTS_SIZE, size_orig, size_want, 6) &&
           poke(base + RVA_SLOTS_CLEAR, clear_orig, clear_want, 6);
}

/* Other programs load this DLL too, and most are smaller */
static uint32_t ProgramSize(unsigned char *base) {
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER *)base;
    return ((IMAGE_NT_HEADERS *)(base + dos->e_lfanew))
        ->OptionalHeader.SizeOfImage;
}

static void install_thread_slots(void) {
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    if (ProgramSize(base) < RVA_SLOTS_CLEAR + 6) return;
    if (ThreadSlotsApply(base))
        rlog("physics: room for 128 threads instead of 16");
    else
        rlog("physics: build mismatch, room for 16 threads is kept");
}
