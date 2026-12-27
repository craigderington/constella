/* M7 offline storage probe. Synthetic accounts only. Never open an existing DB. */
#include "state_lmdb.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#ifdef NDEBUG
#error "state capacity checks require assertions"
#endif

static double seconds(void) {
    struct timespec t;
    assert(clock_gettime(CLOCK_MONOTONIC, &t) == 0);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static void address(uint8_t key[32], size_t i) {
    memset(key, 0, 32);
    for (unsigned j = 0; j < 8; j++) key[j] = (uint8_t)((uint64_t)i >> (8*j));
}

static void inspect(state_db *db, size_t expected, uint8_t root[32]) {
    size_t accounts, nodes;
    assert(!state_db_begin(db, 0));
    assert(!state_db_account_count(db, &accounts) && accounts == expected);
    assert(!state_db_nodes(db, &nodes) && nodes == 2*expected - 1);
    assert(!state_db_root(db, root));
    for (size_t i = 1; i <= accounts; i += 997) {
        uint8_t key[32];
        state_account a;
        address(key, i);
        assert(state_db_account_get(db, key, &a, NULL) == 1);
        assert(a.balance == 3*i && a.nonce == i && a.shares == 1);
    }
    uint8_t key[32];
    state_account a;
    address(key, expected + 1);
    assert(state_db_account_get(db, key, &a, NULL) == 0);
    state_db_abort(db);
}

static int batch(state_db *db, size_t start, size_t count) {
    assert(!state_db_begin(db, 1));
    for (size_t i = start; i < start + count; i++) {
        uint8_t key[32];
        address(key, i);
        state_account a = {.balance = 3*i, .nonce = i, .shares = 1};
        if (state_db_account_set(db, key, &a)) {
            assert(state_db_commit(db) != 0);
            return -1;
        }
    }
    return state_db_commit(db);
}

static void run(size_t map_bytes, size_t limit, int exhaust) {
    char dir[] = "account-probe-XXXXXX";
    assert(mkdtemp(dir) && !chdir(dir));
    state_db *db = state_db_open(".", map_bytes);
    assert(db);
    size_t done = 0;
    double start = seconds();
    uint8_t previous[32], root[32];
    while (done < limit) {
        size_t count = exhaust ? 100 : 5000;
        if (batch(db, done + 1, count)) {
            assert(exhaust && done);
            state_db_close(db);
            db = state_db_open(".", map_bytes);
            assert(db);
            inspect(db, done, root);
            assert(!memcmp(root, previous, 32));
            state_db_close(db);
            db = state_db_open(".", map_bytes * 8);
            assert(db && !batch(db, done + 1, count));
            inspect(db, done + count, root);
            printf("capacity fault: retained %zu accounts, exact root after reopen, retry after expanding map passed\n", done);
            break;
        }
        done += count;
        if (exhaust) {
            inspect(db, done, previous);
            assert(done != limit);
        } else if (done == 100000 || done % 250000 == 0 || done == limit) {
            double loaded = seconds() - start;
            inspect(db, done, previous);
            state_db_close(db);
            double before = seconds();
            db = state_db_open(".", map_bytes);
            assert(db);
            inspect(db, done, root);
            assert(!memcmp(previous, root, 32));
            struct stat data;
            struct rusage usage;
            assert(!stat("data.mdb", &data) && !getrusage(RUSAGE_SELF, &usage));
            printf("accounts=%zu nodes=%zu file_bytes=%lld allocated_bytes=%lld maxrss_kib=%ld elapsed_s=%.3f reopen_and_sample_s=%.3f root=",
                done, 2*done-1, (long long)data.st_size, (long long)data.st_blocks*512,
                usage.ru_maxrss, loaded, seconds()-before);
            for (int i = 0; i < 32; i++) printf("%02x", root[i]);
            puts("");
        }
        fflush(stdout);
    }
    state_db_close(db);
    assert(!unlink("data.mdb") && !unlink("lock.mdb") && !chdir("..") && !rmdir(dir));
}

int main(int argc, char **argv) {
    size_t limit = 1000000;
    if (argc == 2 && !strcmp(argv[1], "500000")) limit = 500000;
    else if (argc == 2 && !strcmp(argv[1], "100000")) limit = 100000;
    else if (argc > 1) return 2;
    run(2u << 20, 100000, 1);
    run((size_t)2 << 30, limit, 0);
}
