#include <mach-o/dyld.h>
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifndef QQ_RUNTIME
#define QQ_RUNTIME "Stem Engine"
#endif

int main(int argc, char **argv) {
    char raw[PATH_MAX], exe[PATH_MAX], directory[PATH_MAX], python[PATH_MAX], script[PATH_MAX];
    uint32_t n = sizeof(raw);
    if (_NSGetExecutablePath(raw, &n) || !realpath(raw, exe)) return 1;
    if (strlcpy(directory, exe, sizeof(directory)) >= sizeof(directory)) return 1;
    char *last = strrchr(directory, '/');
    if (!last) return 1;
    *last = 0;
    if (snprintf(python,sizeof(python),"%s/../Resources/" QQ_RUNTIME "/bin/python3",directory) >= sizeof(python)
        || snprintf(script,sizeof(script),"%s/../Resources/personal-entry.pyc",directory) >= sizeof(script)) return 1;
    char **args = calloc((size_t)argc + 7, sizeof(char *));
    if (!args) return 1;
    args[0] = python; args[1] = "-I"; args[2] = "-X"; args[3] = "utf8"; args[4] = script; args[5] = exe;
    for (int i=1; i<argc; ++i) args[5+i] = argv[i];
    execv(python,args);
    perror("QQ Daddy Python"); return 1;
}

