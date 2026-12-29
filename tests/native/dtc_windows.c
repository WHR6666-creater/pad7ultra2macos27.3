/* Windows CRT compatibility for the historical Linux-hosted DTC frontend.
 * Keep all command semantics, lexing, parsing, tree processing and codecs upstream.
 */
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <stdio.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include "dtc_windows.h"

/* Windows text-mode pipes translate LF and interpret ^Z as end-of-file. */
static void __cdecl dtc_binary_streams(void)
{
    if (_set_fmode(_O_BINARY) ||
        _setmode(_fileno(stdin), _O_BINARY) == -1 ||
        _setmode(_fileno(stdout), _O_BINARY) == -1) {
        fputs("cannot configure binary streams\n", stderr);
        exit(EXIT_FAILURE);
    }
}
#pragma section(".CRT$XCU", read)
__declspec(allocate(".CRT$XCU")) void (__cdecl *dtc_stream_init)(void) = dtc_binary_streams;

struct dtc_windows_directory {
    intptr_t handle;
    struct __finddata64_t item;
    struct dirent entry;
    int pending;
};

DIR *opendir(const char *path)
{
    size_t length = strlen(path);
    DIR *dir;
    char *pattern;
    if (!length || length > 32760) {
        errno = EINVAL;
        return NULL;
    }
    dir = calloc(1, sizeof(*dir));
    pattern = malloc(length + 3);
    if (!dir || !pattern) {
        free(dir);
        free(pattern);
        errno = ENOMEM;
        return NULL;
    }
    memcpy(pattern, path, length);
    if (path[length-1] != '/' && path[length-1] != '\\')
        pattern[length++] = '/';
    pattern[length++] = '*';
    pattern[length] = 0;
    dir->handle = _findfirst64(pattern, &dir->item);
    free(pattern);
    if (dir->handle == -1) {
        free(dir);
        return NULL;
    }
    dir->pending = 1;
    return dir;
}

struct dirent *readdir(DIR *dir)
{
    if (!dir->pending && _findnext64(dir->handle, &dir->item) != 0)
        return NULL;
    dir->pending = 0;
    size_t length = strlen(dir->item.name);
    if (length >= sizeof(dir->entry.d_name)) {
        errno = ENAMETOOLONG;
        return NULL;
    }
    memcpy(dir->entry.d_name, dir->item.name, length + 1);
    return &dir->entry;
}

int closedir(DIR *dir)
{
    int result = _findclose(dir->handle);
    free(dir);
    return result;
}

int lstat(const char *path, struct stat *info)
{
    DWORD attrs = GetFileAttributesA(path);
    if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) {
        /* A link is neither a regular file nor a directory for lstat's caller. */
        memset(info, 0, sizeof(*info));
        return 0;
    }
    return stat(path, info);
}

char *optarg;
int optind = 1;

/* As in GNU getopt_long, retain positional argument order even after permutation. */
static void consume(char **argv, int start, int count)
{
    for (int n = 0; n < count; ++n) {
        char *saved = argv[start + n];
        memmove(argv + optind + 1, argv + optind,
                (size_t)(start + n - optind) * sizeof(*argv));
        argv[optind++] = saved;
    }
}

static int long_option(int argc, char **argv, int word, const struct option *options, int *index)
{
    char *name = argv[word] + 2;
    char *equals = strchr(name, '=');
    size_t len = equals ? (size_t)(equals - name) : strlen(name);
    int match = -1, count = 1;
    if (!len) {
        consume(argv, word, 1);
        return equals ? '?' : -1;
    }
    for (int i = 0; options[i].name; ++i) {
        if (strncmp(name, options[i].name, len) != 0)
            continue;
        if (!options[i].name[len]) {
            match = i;
            break;
        }
        match = match == -1 ? i : -2;
    }
    if (match < 0 || (equals && options[match].has_arg == no_argument)) {
        consume(argv, word, 1);
        return '?';
    }
    const struct option *option = options + match;
    if (equals) {
        optarg = equals + 1;
    } else if (option->has_arg == required_argument) {
        if (word + 1 >= argc) {
            consume(argv, word, 1);
            return '?';
        }
        optarg = argv[word + 1];
        ++count;
    }
    consume(argv, word, count);
    if (index)
        *index = match;
    if (option->flag) {
        *option->flag = option->val;
        return 0;
    }
    return option->val;
}

int getopt_long(int argc, char **argv, const char *shorts,
                const struct option *longs, int *longindex)
{
    static int word;
    static char *cluster;
    int count = 1;
    optarg = NULL;
    if (optind == 0) {
        cluster = NULL;
        optind = 1;
    }
    if (!cluster) {
        word = optind;
        while (word < argc && !(argv[word][0] == '-' && argv[word][1]))
            ++word;
        if (word == argc)
            return -1;
        if (argv[word][1] == '-')
            return long_option(argc, argv, word, longs, longindex);
        cluster = argv[word] + 1;
    }
    int opt = (unsigned char)*cluster++;
    const char *spec = strchr(shorts, opt);
    if (!spec || opt == ':') {
        opt = '?';
    } else if (spec[1] == ':') {
        if (*cluster) {
            optarg = cluster;
        } else if (spec[2] != ':') {
            if (word + 1 < argc) {
                optarg = argv[word + 1];
                ++count;
            } else {
                opt = shorts[0] == ':' ? ':' : '?';
            }
        }
        cluster = NULL;
    }
    if (!cluster || !*cluster) {
        consume(argv, word, count);
        cluster = NULL;
    }
    return opt;
}
