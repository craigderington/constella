/* Offline M7 storage workload. Every path is inside a fresh disposable directory.
 * No consensus, validator, serving, key files, or network access. */
#include "state_lmdb.h"
#include <assert.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef NDEBUG
#error "run with assertions enabled"
#endif

#if MIXED_ACCOUNTS == 100000
enum { N = 100000, HOT = 1000, LIMITED_BATCH = 512, PRESSURE_BYTES = 400 << 20 };
#elif MIXED_ACCOUNTS == 250000
enum { N = 250000, HOT = 1250, LIMITED_BATCH = 2048, PRESSURE_BYTES = 320 << 20 };
#else
#error "select a supported account count"
#endif
enum { MAP_BYTES = 512 << 20 };

static double now(void) {
    struct timespec t;
    assert(!clock_gettime(CLOCK_MONOTONIC, &t));
    return t.tv_sec + t.tv_nsec * 1e-9;
}

static uint64_t metric(const char *path) {
    FILE *f = fopen(path, "r");
    uint64_t n;
    assert(f && fscanf(f, "%" SCNu64, &n) == 1 && !fclose(f));
    return n;
}

static uint64_t memory_stat(const char *name) {
    FILE *f = fopen("/sys/fs/cgroup/memory.stat", "r");
    char field[96];
    uint64_t n;
    assert(f);
    while (fscanf(f, "%95s %" SCNu64, field, &n) == 2) {
        if (!strcmp(field, name)) {
            assert(!fclose(f));
            return n;
        }
    }
    abort();
}

static void address(uint8_t key[32], unsigned i) {
    memset(key, 0, 32);
    for (unsigned j = 0; j < 4; ++j) key[j] = (uint8_t)(i >> (8*j));
}

static void update(state_db *db, unsigned i, unsigned delta) {
    uint8_t key[32];
    state_account a;
    address(key, i);
    assert(state_db_account_get(db, key, &a, NULL) == 1);
    a.balance += delta;
    a.nonce++;
    a.shares += 2;
    assert(!state_db_account_set(db, key, &a));
}

static void inspect(state_db *db, int complete, uint8_t root[32]) {
    size_t accounts, nodes;
    assert(!state_db_begin(db, 0));
    assert(!state_db_account_count(db, &accounts) && accounts == N);
    assert(!state_db_nodes(db, &nodes) && nodes == 2*N - 1);
    assert(!state_db_root(db, root));
    if (complete) {
        for (unsigned i = 1; i <= N; ++i) {
            uint8_t key[32];
            state_account a;
            address(key, i);
            unsigned extra = i <= HOT ? N / (4 * HOT) : 0;
            assert(state_db_account_get(db, key, &a, NULL) == 1);
            assert(a.balance == 3*i + 1 + 7*extra && a.nonce == i + 1 + extra && a.shares == 3 + 2*extra);
        }
    }
    state_db_abort(db);
}

static void report(const char *phase, double start, const uint8_t root[32]) {
    struct rusage usage;
    struct stat file;
    assert(!stat("data.mdb", &file) && !getrusage(RUSAGE_SELF, &usage));
    printf("phase=%s elapsed_s=%.3f file_bytes=%lld allocated_bytes=%lld maxrss_kib=%ld "
           "cgroup_bytes=%" PRIu64 " peak_bytes=%" PRIu64 " anon_bytes=%" PRIu64 " cache_bytes=%" PRIu64 " root=",
           phase, now() - start, (long long)file.st_size, (long long)file.st_blocks*512,
           usage.ru_maxrss, metric("/sys/fs/cgroup/memory.current"), metric("/sys/fs/cgroup/memory.peak"),
           memory_stat("anon"), memory_stat("file"));
    for (int j = 0; j < 32; j++) printf("%02x", root[j]);
    puts("");
    fflush(stdout);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    int limited = !strcmp(argv[1], "limited");
    assert(limited || !strcmp(argv[1], "reference"));
    unsigned batch = limited ? LIMITED_BATCH : 4096;
    char dir[] = "mixed-XXXXXX";
    assert(mkdtemp(dir) && !chdir(dir));
    printf("mode=%s accounts=%d hot=%d updates=%d missing_reads=%d batch=%u map_bytes=%d recovery_pressure_bytes=%d\n",
           argv[1], N, HOT, N + N/4, N/16, batch, MAP_BYTES, limited ? PRESSURE_BYTES : 0);
    fflush(stdout);

    uint8_t key[32], before[32], after[32];
    double start = now();
    state_db *db = state_db_open(".", MAP_BYTES);
    assert(db);
    for (unsigned n = 0; n < N; n += batch) {
        assert(!state_db_begin(db, 1));
        for (unsigned i = n+1; i <= n+batch && i <= N; ++i) {
            address(key, i);
            state_account a = {.balance=3*i, .nonce=i, .shares=1};
            assert(!state_db_account_set(db, key, &a));
        }
        assert(!state_db_commit(db));
    }
    inspect(db, 0, before);
    report("load", start, before);

    start = now();
    for (unsigned n = 0; n < N; n += batch) {
        assert(!state_db_begin(db, 1));
        for (unsigned i = n; i < n+batch && i < N; ++i) {
            /* 8191 is coprime to N, so every account gets one update. */
            update(db, 1 + (8191*i) % N, 1);
            if (i % 4 == 0) update(db, 1 + (i/4) % HOT, 7);
            if (i % 16 == 0) {
                state_account absent;
                address(key, N + 1 + i);
                assert(state_db_account_get(db, key, &absent, NULL) == 0);
            }
        }
        assert(!state_db_commit(db));
    }
    inspect(db, 0, before);
    report("mixed", start, before);
    state_db_close(db);

    /* Distinguish normal memory peak from the deliberate pressure phase.
     * Simulate process loss with a dirty write transaction, never signal a host PID. */
    start = now();
    volatile unsigned char *pressure = NULL;
    if (limited) {
        pressure = malloc(PRESSURE_BYTES);
        assert(pressure);
        for (size_t i = 0; i < PRESSURE_BYTES; i += 4096) pressure[i] = 1;
    }
    pid_t child = fork();
    assert(child >= 0);
    if (!child) {
        db = state_db_open(".", MAP_BYTES);
        assert(db && !state_db_begin(db, 1));
        for (unsigned i = 1; i <= 512; ++i) update(db, i, 999);
        assert(!state_db_root(db, after) && memcmp(before, after, 32));
        _exit(73);
    }
    int status;
    assert(waitpid(child, &status, 0) == child && WIFEXITED(status) && WEXITSTATUS(status) == 73);
    db = state_db_open(".", MAP_BYTES);
    assert(db);
    inspect(db, 0, after);
    assert(!memcmp(before, after, 32));
    report("crash_reopen", start, after);
    start = now();
    inspect(db, 1, after);
    assert(!memcmp(before, after, 32));
    report("full_scan", start, after);
    state_db_close(db);
    free((void *)pressure);
    return 0; /* The container owns the disposable database. */
}
