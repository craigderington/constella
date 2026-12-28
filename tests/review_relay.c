/* This test entry point is restricted to the disposable fork fixture. */
#include "params.h"
#include "node.h"
#include <stdlib.h>
#include <string.h>
_Static_assert(CONSTELLA_NETWORK == 8 && NETWORK_MARKER == 10 &&
               GENESIS_TIME == 1767225600ULL, "disposable local fixture required");

int main(void) {
    const char *peers = getenv("CONSTELLA_PEERS");
    if (peers && *peers && strcmp(peers, "127.0.0.1:17045") && strcmp(peers, "127.0.0.1:17046")) return 1;
    if (setenv("CONSTELLA_MINE", "0", 1) || setenv("CONSTELLA_PRIVATE_NET", "1", 1) ||
        unsetenv("CONSTELLA_ADVERTISE")) return 1;
    return node_run();
}
