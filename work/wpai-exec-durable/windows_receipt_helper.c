/* Direct native qualification helper: bounded binary input, SHA-256, no child
 * processes, no file writes. The nonzero-exit control uses the same executable.
 * This is a test fixture, not an application sandbox or production route. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv)
{
    unsigned char input[4097];
    unsigned char output[32];
    BCRYPT_ALG_HANDLE algorithm = NULL;
    NTSTATUS status;
    size_t count;

    /* Independent lifecycle calibration: no I/O or computation needed.
     * Normal receipt execution supplies no arguments. */
    if (argc == 2 && strcmp(argv[1], "--probe-noop") == 0)
        return 0;
    if (argc != 1)
        return 4;

    if (_setmode(_fileno(stdin), _O_BINARY) == -1 ||
        _setmode(_fileno(stdout), _O_BINARY) == -1)
        return 4;
    count = fread(input, 1, sizeof input, stdin);
    if (ferror(stdin) || count == 0 || count > 4096 || !feof(stdin))
        return 4;
    if (count == 6 && memcmp(input, "reject", 6) == 0)
        return 3;

    status = BCryptOpenAlgorithmProvider(&algorithm, BCRYPT_SHA256_ALGORITHM, NULL, 0);
    if (status != 0)
        return 5;
    status = BCryptHash(algorithm, NULL, 0, input, (ULONG)count,
                        output, (ULONG)sizeof output);
    if (BCryptCloseAlgorithmProvider(algorithm, 0) != 0 || status != 0)
        return 5;
    if (fwrite(output, 1, sizeof output, stdout) != sizeof output ||
        fflush(stdout) != 0)
        return 6;
    return 0;
}
