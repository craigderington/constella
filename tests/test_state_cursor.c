/* Offline fork and interruption tests. Only v6 has a real admission fixture.
 * Both profiles use synthetic accounting records for the deep fork. */
#include <assert.h>
#include "../src/chain.c"
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#if CONSTELLA_NETWORK == 7
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

#ifdef NDEBUG
#error "cursor checks require assertions"
#endif

static unsigned comparisons;
#if CONSTELLA_NETWORK == 7
static double switch_ms;
#endif
static void compare(int parent) {
    uint8_t expected[32], actual[32];
    int before = chain_tip();
    assert(!chain_parent_checkpoint(parent, expected));
#if CONSTELLA_NETWORK == 7
    struct timespec start, end;
    assert(!clock_gettime(CLOCK_MONOTONIC, &start));
#endif
    assert(!ledger_disk_parent(&validation_cursor, parent, actual));
#if CONSTELLA_NETWORK == 7
    assert(!clock_gettime(CLOCK_MONOTONIC, &end));
    switch_ms = (end.tv_sec - start.tv_sec) * 1000.0 + (end.tv_nsec - start.tv_nsec) / 1e6;
#endif
    assert(ledger_tip(&validation_cursor) == parent && chain_tip() == before);
    assert(!memcmp(actual, expected, 32));
    if (parent == before) {
        assert(!chain_tip_checkpoint(parent, actual));
        assert(!memcmp(actual, expected, 32));
    } else {
        assert(chain_tip_checkpoint(parent, actual));
    }
    /* Independent Go replay of both synthetic branch tips. */
    if (parent == 1025 || parent == 1794) {
#if CONSTELLA_NETWORK == 7
        const char *pin = parent == 1025 ?
            "a22811145c44ec7f690eee5b8bc95e698dfe363f90a1f8b441b3252d5e8c91e7" :
            "54b16eeef2b65331b679cb186de250b22894a29c160afa911e5fe306252fdf4e";
#elif CONSTELLA_NETWORK == 6
        const char *pin = parent == 1025 ?
            "3057011eeb3962d8d982552ca9599f588b212896a17c65a9c0ed424a2384d051" :
            "7229a016358b8a5d6dc50ead1739a5e0e1b02b410eb9d0d4d3ea29715ee5dd8f";
#else
#error "unqualified cursor fixture profile"
#endif
        uint8_t go[32];
        assert(!hex_dec(go, sizeof go, pin) && !memcmp(go, actual, 32));
    }
    assert(!validation_cursor.a && !validation_cursor.idx && !validation_cursor.n);
    comparisons++;
}

static int synthetic(int parent, int branch, int best) {
    entry_t p;
    assert(!chain_header(parent, &p));
    int index = chain_count();
    sci_t claims[2] = {{2u * index, SCI_G_MIN}, {2u * index + 1, SCI_G_MIN + 8}};
    entry_t e = {.height = p.height + 1, .parent = parent, .work = p.work + 1,
                 .tlen = index % 127 ? SHARE_K : BLOCK_K, .nsci = 2, .sci = claims};
    e.s = (share_t){.version = SHARE_VERSION, .height = e.height, .rsv = NETWORK_MARKER,
                    .time = GENESIS_TIME + index, .bits = GENESIS_BITS};
    e.s.miner[0] = (uint8_t)index;
    e.s.miner[1] = (uint8_t)(index >> 8);
    e.s.miner[2] = (uint8_t)branch;
    memcpy(e.s.prev, p.id, 32);
    assert(!ledger_disk_parent(&validation_cursor, parent, e.s.parent_state));
    assert(!share_root(e.s.tx_root, NULL, 0, claims, 2));
    share_id(e.id, &e.s);
    uint8_t msg[SHARE_MSG_MAX];
    size_t len = share_msg(msg, sizeof msg, &e.s, NULL, 0, claims, 2);
    assert(len && !save_entry(&e, msg, len, best));
    return index;
}

static int interrupted_at;
static int stop_rewind(void) {
    if (!interrupted_at && ledger_tip(&validation_cursor) == 801) interrupted_at = 801;
    return interrupted_at != 0;
}
static void reopen(const char *path) {
    recovery_close();
    assert(!chain_init(path, NULL));
}

#if CONSTELLA_NETWORK == 7
/* Kill a separate writer between steps. The parent owns no open database
 * handles across fork and revalidates the last committed group by full replay. */
static int crash_tip;
static int crash_during_move(void) {
    if (ledger_tip(&validation_cursor) == crash_tip) raise(SIGKILL);
    return 0;
}
static void crash_and_reopen(const char *path, int target, int at, int expected) {
    int canonical = chain_tip(), status;
    recovery_close();
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        uint8_t root[32];
        assert(!chain_init(path, NULL));
        crash_tip = at;
        chain_set_interrupt(crash_during_move);
        (void)ledger_disk_parent(&validation_cursor, target, root);
        _exit(1);
    }
    assert(waitpid(child, &status, 0) == child);
    assert(WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
    assert(!chain_init(path, NULL));
    assert(ledger_tip(&validation_cursor) == expected && chain_tip() == canonical);
    compare(expected);
    printf("v7 forced exit at %d, recovered cursor %d, canonical %d\n", at, expected, canonical);
}
#endif

int main(int argc, char **argv) {
#if CONSTELLA_NETWORK == 6
    assert(argc == 3);
    assert(!chain_init(argv[1], NULL));
    assert(chain_count() == 30);
    for (int i = 0; i < chain_count(); i++) compare(i);
    int real_tip = chain_tip();
    compare(real_tip);
    reopen(argv[1]);
    compare(real_tip);
    assert(chain_tip() == real_tip);
    printf("29 proof fixture: restart, all branch checkpoints match full replay\n");
    recovery_close();

    const char *deep = argv[2];
#else
    /* Never open an existing directory with synthetic mainnet records. */
    assert(argc == 2 && !mkdir(argv[1], 0700));
    const char *deep = argv[1];
#endif
    assert(!chain_init(deep, NULL) && chain_count() == 1);
    for (int i = 1; i <= 1025; ++i) {
        assert(synthetic(chain_tip(), 1, 1) == i);
        if (i == 1 || i % 256 <= 1 || i % 256 == 255) compare(i);
    }
    int original = chain_tip(), side = 257;
    compare(original);
    for (int i = 0; i < 640; i++) side = synthetic(side, 2, 0);
    assert(chain_tip() == original);
    compare(side);
    reopen(deep);
    assert(ledger_tip(&validation_cursor) == side && chain_tip() == original);
    compare(side);
    compare(original);

    /* Stop while rewinding. Only completed transitions may survive. */
    chain_set_interrupt(stop_rewind);
    uint8_t root[32];
    assert(ledger_disk_parent(&validation_cursor, side, root) == -1);
    /* A latched stop also interrupts the context check on reload. The
     * in-memory cursor must remain unavailable until a verified reopen. */
    assert(interrupted_at == 801 && ledger_tip(&validation_cursor) == -1);
    assert(chain_tip() == original);
    chain_set_interrupt(NULL);
    reopen(deep);
    int prefix = ledger_tip(&validation_cursor);
    assert(prefix == interrupted_at && chain_tip() == original);
    compare(prefix);
#if CONSTELLA_NETWORK == 7
    /* One and 31 uncommitted steps in each direction, then a complete
     * group plus a partial group. The fork point is 257 on both paths. */
    crash_and_reopen(deep, side, 800, 801);
    crash_and_reopen(deep, side, 770, 801);
    crash_and_reopen(deep, side, 768, 769);
    crash_and_reopen(deep, side, 1026, 257);
    crash_and_reopen(deep, side, 1056, 257);
    crash_and_reopen(deep, side, 1100, 1089);
    crash_and_reopen(deep, side, 1664, 1633);
#endif
    compare(side);
    assert(chain_tip() == original);
    for (int i = 0; i < 129; ++i) side = synthetic(side, 2, i == 128);
    assert(chain_tip() == side && chain_at_height(258) == original + 1);
    compare(original);
    compare(side);
    reopen(deep);
    compare(side);
    assert(chain_tip() == side && chain_count() == 1795);
#if CONSTELLA_NETWORK == 7
    /* Alternate the validation cursor. The canonical chain must never move. */
    for (int i = 0; i < 8; ++i) {
        int parent = i % 2 ? side : original;
        compare(parent);
        printf("v7 cursor switch=%d parent=%d elapsed_ms=%.3f\n", i + 1, parent, switch_ms);
        if (i == 2 || i == 7) {
            reopen(deep);
            assert(ledger_tip(&validation_cursor) == parent && chain_tip() == side);
            compare(parent);
        }
    }
#endif
    recovery_close();
    struct rusage usage;
    assert(!getrusage(RUSAGE_SELF, &usage));
    printf("synthetic: 1794 shares, 768-deep reorg, max science lanes, interruption at %d, "
           "restart OK, %u total comparisons, maxrss_kib=%ld\n", prefix, comparisons, usage.ru_maxrss);
    return 0;
}
