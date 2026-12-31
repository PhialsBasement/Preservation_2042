/* Seed the normal config event when headless startup omits menu login.
   The temporary one-bucket EASTL map only borrows static strings. Native
   140b51750, called synchronously by CfgCaptureInvoke, makes owned copies.
   Never run a native destructor on this temporary map or its strings. */
typedef struct {
    uint64_t data;
    uint32_t length, capacity;
    uint64_t allocator;
} HeadlessConfigString;
typedef struct {
    HeadlessConfigString key, value;
    uint64_t next;
} HeadlessConfigNode;
typedef struct {
    uint64_t padding, buckets;
    uint32_t bucket_count, size;
    float max_load;
    uint32_t padding1, next_resize, padding2;
    uint64_t allocator;
    uint8_t valid, padding3[7];
} HeadlessConfigMap;
_Static_assert(sizeof(HeadlessConfigString) == 0x18, "native string layout");
_Static_assert(sizeof(HeadlessConfigNode) == 0x38, "native node layout");
_Static_assert(sizeof(HeadlessConfigMap) == 0x38, "native config layout");

static int HeadlessConfigBorrow(HeadlessConfigString *out,
                                const char *text, uint64_t allocator) {
    if (!text) return 0;
    size_t length = strlen(text);
    if (length > UINT32_C(0x7fffffff)) return 0;
    out->data = (uint64_t)(uintptr_t)text;
    out->length = (uint32_t)length;
    out->capacity = (uint32_t)length | UINT32_C(0x80000000);
    out->allocator = allocator;
    return 1;
}

/* Game thread only; the caller has already selected headless startup. */
static int HeadlessConfigSeed(uint64_t owner) {
    if (g_cfgHave) return 1;
    static const uint8_t copy_prefix[] = {
        0x40, 0x55, 0x56, 0x41, 0x54, 0x41, 0x55, 0x48,
        0x83, 0xec, 0x38, 0x8b, 0x02, 0x4c, 0x8b, 0xe2,
        0x89, 0x01, 0x48, 0x8b, 0xf1, 0x8b, 0x42, 0x10,
    };
    uint64_t fields[2], allocator_word;
    uint8_t code[sizeof copy_prefix];
    if (!owner || !DsReadNative(owner, fields, sizeof fields) ||
        fields[0] != ImgAddr(RVA_ONLINESVC_VT) || !fields[1] ||
        !DsReadNative(fields[1], &allocator_word, sizeof allocator_word) ||
        !DsReadNative(ImgAddr(RVA_CFGMAP_COPY), code, sizeof code) ||
        memcmp(code, copy_prefix, sizeof code)) return 0;

    const size_t count = sizeof HEADLESS_RELEASE_CONFIG /
                         sizeof HEADLESS_RELEASE_CONFIG[0];
    if (!count || count > UINT32_MAX ||
        count > SIZE_MAX / sizeof(HeadlessConfigNode)) return 0;
    HeadlessConfigNode *nodes = calloc(count, sizeof *nodes);
    if (!nodes) return 0;
    for (size_t i = 0; i < count; i++) {
        if (!HEADLESS_RELEASE_CONFIG[i].key ||
            !HEADLESS_RELEASE_CONFIG[i].key[0] ||
            !HeadlessConfigBorrow(&nodes[i].key,
                                 HEADLESS_RELEASE_CONFIG[i].key, fields[1]) ||
            !HeadlessConfigBorrow(&nodes[i].value,
                                 HEADLESS_RELEASE_CONFIG[i].value, fields[1])) {
            free(nodes);
            return 0;
        }
        nodes[i].next = i + 1 < count ? (uint64_t)(uintptr_t)&nodes[i + 1] : 0;
    }
    uint64_t buckets[2] = {(uint64_t)(uintptr_t)nodes, UINT64_MAX};
    HeadlessConfigMap source = {0};
    source.buckets = (uint64_t)(uintptr_t)buckets;
    source.bucket_count = 1;
    source.size = (uint32_t)count;
    source.max_load = 1.0f;
    source.next_resize = 1;
    source.allocator = fields[1];
    source.valid = 1;
    CfgCaptureInvoke(&source, NULL);
    free(nodes);
    return g_cfgHave != 0;
}
