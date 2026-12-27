/* Disposable 8 MiB filesystem only. Exercise process death and real write
 * exhaustion independently of the LMDB map limit and of production data. */
#include "state_lmdb.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/statvfs.h>
#include <sys/wait.h>
#include <unistd.h>

#ifdef NDEBUG
#error "storage fault checks require assertions"
#endif

static state_db *open_db(void) {
    state_db *db = state_db_open(".", 64u << 20);
    assert(db);
    return db;
}

static void key_for(uint8_t key[32], size_t i) {
    memset(key, 0, 32);
    for (unsigned j = 0; j < 8; j++) key[j] = (uint8_t)((uint64_t)i >> (8*j));
}

static void add_batch(state_db *db, size_t first, size_t count) {
    assert(!state_db_begin(db, 1));
    for (size_t i = first; i < first + count; ++i) {
        uint8_t key[32];
        key_for(key, i);
        state_account a = {.balance = 3*i, .nonce = i, .shares = 1};
        assert(!state_db_account_set(db, key, &a));
    }
}

static void verify(size_t n, uint8_t root[32]) {
    state_db *db = open_db();
    size_t accounts, nodes;
    assert(!state_db_begin(db, 0) && !state_db_root(db, root));
    assert(!state_db_account_count(db, &accounts) && accounts == n);
    assert(!state_db_nodes(db, &nodes) && nodes == 2*n-1);
    for (size_t i = 1; i <= n+1; ++i) {
        state_account a;
        uint8_t key[32];
        key_for(key, i);
        int found = state_db_account_get(db, key, &a, NULL);
        assert(found == (i <= n));
        if (found) assert(a.balance == 3*i && a.nonce == i && a.shares == 1);
    }
    state_db_close(db);
}

int main(void) {
    struct statvfs fs;
    assert(!statvfs(".", &fs) && fs.f_frsize * fs.f_blocks == (8u << 20));
    char dir[] = "fault-XXXXXX";
    assert(mkdtemp(dir) && !chdir(dir));
    state_db *db = open_db();
    add_batch(db, 1, 1000);
    assert(!state_db_commit(db));
    state_db_close(db);
    uint8_t original[32], actual[32];
    verify(1000, original);

    pid_t child = fork();
    assert(child != -1);
    if (!child) {
        db = open_db();
        add_batch(db, 1001, 2000);
        raise(SIGKILL);
        _exit(1);
    }
    int status;
    assert(waitpid(child, &status, 0) == child && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL);
    verify(1000, actual);
    assert(!memcmp(original, actual, 32));
    puts("killed uncommitted writer: 1000 accounts and exact root intact");

    db = open_db();
    add_batch(db, 1001, 2000);
    int fd = open("reserve", O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(fd >= 0);
    char page[4096] = {0};
    ssize_t n;
    do { n = write(fd, page, sizeof page); } while (n > 0);
    assert(n == -1 && errno == ENOSPC && !close(fd));
    assert(!statvfs(".", &fs) && fs.f_bavail == 0);
    assert(state_db_commit(db) != 0);
    state_db_close(db);
    assert(!unlink("reserve"));
    verify(1000, actual);
    assert(!memcmp(original, actual, 32));
    db = open_db();
    add_batch(db, 1001, 2000);
    assert(!state_db_commit(db));
    state_db_close(db);
    verify(3000, actual);
    assert(memcmp(original, actual, 32));
    puts("filesystem ENOSPC: rejected commit, exact root intact, all 3000 accounts verified after retry");
    return 0;
}
