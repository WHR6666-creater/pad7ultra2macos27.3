/* Windows host declarations for the upstream DTC build. No device-tree code. */
#ifndef JINGHU_DTC_WINDOWS_H
#define JINGHU_DTC_WINDOWS_H
#include <io.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <string.h>

#ifndef S_ISDIR
#define S_ISDIR(m) (((m) & _S_IFMT) == _S_IFDIR)
#endif
#ifndef S_ISREG
#define S_ISREG(m) (((m) & _S_IFMT) == _S_IFREG)
#endif
#define strcasecmp _stricmp
#define open(...) _open(__VA_ARGS__)
#define close(...) _close(__VA_ARGS__)
#define read(...) _read(__VA_ARGS__)
#define write(...) _write(__VA_ARGS__)

/* util.h only annotates die() on a GNU target. Its definition calls exit(1). */
#ifdef DTC_UPSTREAM_C
__declspec(noreturn) static inline void die(const char *str, ...);
#endif

struct dirent { char d_name[260]; };
typedef struct dtc_windows_directory DIR;
DIR *opendir(const char *path);
struct dirent *readdir(DIR *dir);
int closedir(DIR *dir);
int lstat(const char *path, struct stat *info);

enum { no_argument, required_argument, optional_argument };
struct option { const char *name; int has_arg; int *flag; int val; };
extern char *optarg;
extern int optind;
int getopt_long(int argc, char **argv, const char *shorts,
                const struct option *longs, int *longindex);
#endif
