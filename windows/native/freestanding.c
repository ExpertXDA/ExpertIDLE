/* First-party memory helpers for MSVC /NODEFAULTLIB builds. No CRT dependency.
 * Volatile accesses keep the compiler from replacing these loops with calls
 * back to memcpy/memset. Only byte storage is accessed; no alignment assumed.
 */
typedef unsigned long long eid_size;
void *memcpy(void *destination, const void *source, eid_size count);
void *memset(void *destination, int value, eid_size count);
#ifdef _MSC_VER
#pragma function(memcpy, memset)
#endif

void *memcpy(void *destination, const void *source, eid_size count) {
    volatile unsigned char *out = destination;
    const volatile unsigned char *in = source;
    for (eid_size index = 0; index < count; ++index) out[index] = in[index];
    return destination;
}

void *memset(void *destination, int value, eid_size count) {
    volatile unsigned char *out = destination;
    for (eid_size index = 0; index < count; ++index) out[index] = (unsigned char)value;
    return destination;
}
