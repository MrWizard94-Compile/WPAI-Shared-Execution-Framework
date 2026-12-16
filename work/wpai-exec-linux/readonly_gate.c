/* S2c3a: experimental Linux read-only workload gate.
 * Build with the host C compiler and Linux UAPI headers; no privileges.
 * Restricts covered filesystem mutations, not all process/IPC/network effects.
 * The gate is released only by the independent cgroup owner.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/landlock.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

static int restrict_writes(void) {
    long abi = syscall(SYS_landlock_create_ruleset, NULL, 0,
                       LANDLOCK_CREATE_RULESET_VERSION);
    if (abi < 3) {
        fprintf(stderr, "Landlock ABI >= 3 required (observed %ld)\n", abi);
        return -1;
    }
    /* No allow rules for these mutation rights. Read and execute are not
       handled. Inherited descriptors are not covered; the parent supplies
       only the bounded standard streams and the one-byte gate. */
    struct landlock_ruleset_attr rules = {0};
    rules.handled_access_fs =
        LANDLOCK_ACCESS_FS_WRITE_FILE | LANDLOCK_ACCESS_FS_REMOVE_DIR |
        LANDLOCK_ACCESS_FS_REMOVE_FILE | LANDLOCK_ACCESS_FS_MAKE_CHAR |
        LANDLOCK_ACCESS_FS_MAKE_DIR | LANDLOCK_ACCESS_FS_MAKE_REG |
        LANDLOCK_ACCESS_FS_MAKE_SOCK | LANDLOCK_ACCESS_FS_MAKE_FIFO |
        LANDLOCK_ACCESS_FS_MAKE_BLOCK | LANDLOCK_ACCESS_FS_MAKE_SYM |
        LANDLOCK_ACCESS_FS_REFER | LANDLOCK_ACCESS_FS_TRUNCATE;
    int fd = (int)syscall(SYS_landlock_create_ruleset, &rules, sizeof(rules), 0);
    if (fd < 0) {
        perror("landlock_create_ruleset");
        return -1;
    }
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) < 0 ||
        syscall(SYS_landlock_restrict_self, fd, 0) < 0) {
        perror("landlock_restrict_self");
        close(fd);
        return -1;
    }
    close(fd);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 2 && argv[1][0] == '-' && argv[1][1] == 'p' && argv[1][2] == '\0') {
        return restrict_writes() == 0 ? 0 : 77;
    }
    if (argc < 3 || argv[2][0] != '/') return 125;
    char *end = NULL;
    errno = 0;
    long gate = strtol(argv[1], &end, 10);
    if (errno || end == argv[1] || *end || gate < 3 || gate > 1048576) return 125;
    char token = 0;
    ssize_t n = read((int)gate, &token, 1);
    close((int)gate);
    if (n != 1 || token != 'G') return 125;
    if (restrict_writes() != 0) return 126;
    execv(argv[2], &argv[2]);
    perror("execv");
    return 126;
}
