/* Local host test only. Link against the separately checked BSD-2-Clause
 * option of libfdt. Never use this test harness as a firmware reader. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#include <libfdt.h>

#define BLOB_LIMIT (2u * 1024u * 1024u)

static void emit_hex(const void *value, size_t n)
{
    static const char digits[] = "0123456789abcdef";
    const unsigned char *bytes = value;
    for (size_t i = 0; i < n; i++) {
        putchar(digits[bytes[i] >> 4]);
        putchar(digits[bytes[i] & 15]);
    }
}

static int inspect(const void *blob, size_t length)
{
    int len, tag, node, reservations;
    char path[1026];

    if (fdt_check_full(blob, length) != 0)
        return 2;
    if (length != fdt_totalsize(blob) || fdt_version(blob) != 17)
        return 2;
    /* Do not emit full properties unless the fixture is marked synthetic. */
    if (!fdt_getprop(blob, 0, "jinghu,synthetic", &len) || len != 0)
        return 3;
    reservations = fdt_num_mem_rsv(blob);
    if (reservations < 0)
        return 4;
    for (int i = 0; i < reservations; i++) {
        uint64_t address, size;
        if (fdt_get_mem_rsv(blob, i, &address, &size) != 0)
            return 4;
        printf("R %llu %llu\n", (unsigned long long)address, (unsigned long long)size);
    }
    node = -1;
    while ((node = fdt_next_node(blob, node, NULL)) >= 0) {
        if (fdt_get_path(blob, node, path, (int)sizeof(path)) != 0)
            return 5;
        int depth = fdt_node_depth(blob, node);
        if (depth < 0)
            return 5;
        printf("N %d ", depth);
        emit_hex(path, strlen(path));
        putchar('\n');
        fdt_for_each_property_offset(tag, blob, node) {
            const char *key = NULL;
            const void *data = fdt_getprop_by_offset(blob, tag, &key, &len);
            if (!key || !data || len < 0)
                return 6;
            printf("P ");
            emit_hex(key, strlen(key));
            putchar(' ');
            emit_hex(data, (size_t)len);
            putchar('\n');
        }
        if (tag != -FDT_ERR_NOTFOUND)
            return 6;
    }
    if (node != -FDT_ERR_NOTFOUND || ferror(stdout))
        return 7;
    return 0;
}

int main(void)
{
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) < 0)
        return 8;
#endif
    void *data = malloc(BLOB_LIMIT + 1);
    if (!data)
        return 9;
    size_t n = fread(data, 1, BLOB_LIMIT + 1, stdin);
    int status = 10;
    if (!ferror(stdin) && n <= BLOB_LIMIT)
        status = inspect(data, n);
    free(data);
    return status;
}
