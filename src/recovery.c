#include "recovery.h"
#if CONSTELLA_RECOVERY
#include "vendor/lmdb/lmdb.h"
#include "util.h"
#include "tx.h"
#include "vendor/monocypher.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

static MDB_env *environment;
static MDB_txn *writing;
static MDB_dbi databases[REC_DATABASES];
static int locked = -1, directory_fd = -1, bad;

static int failure(const char *operation, int code) {
    if (!bad) log_msg("recovery: %s: %s", operation, mdb_strerror(code));
    bad = code ? code : MDB_CORRUPTED;
    return -1;
}

void recovery_fail(const char *operation) { (void)failure(operation, MDB_CORRUPTED); }
int recovery_failed(void) { return bad; }
int recovery_enabled(void) { return environment != NULL; }

void recovery_checksum(uint8_t out[32], const void *value, size_t length) {
    crypto_blake2b_ctx context;
    uint8_t network[8]; tx_chain_id(network);
    const char domain[] = "CONSTELLA-LMDB-RECOVERY1";
    crypto_blake2b_init(&context, 32);
    crypto_blake2b_update(&context, (const uint8_t *)domain, sizeof domain - 1);
    crypto_blake2b_update(&context, network, sizeof network);
    crypto_blake2b_update(&context, value, length);
    crypto_blake2b_final(&context, out);
}

void recovery_abort(void) {
    if (writing) mdb_txn_abort(writing);
    writing = NULL;
}

void recovery_close(void) {
    recovery_abort();
    if (environment) mdb_env_close(environment);
    environment = NULL;
    if (locked >= 0) close(locked);
    if (directory_fd >= 0) close(directory_fd);
    locked = directory_fd = -1;
    memset(databases, 0, sizeof databases);
}

int recovery_open(const char *directory) {
    if (environment) return -1;
    bad = 0;
    int parent = open(directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (parent < 0) return -1;
    if (mkdirat(parent, "state.lmdb", 0700) && errno != EEXIST) { close(parent); return -1; }
    if (fsync(parent)) { close(parent); return -1; }
    directory_fd = openat(parent, "state.lmdb", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    close(parent);
    struct stat st;
    if (directory_fd < 0 || fstat(directory_fd, &st) || st.st_uid != geteuid() || (st.st_mode & 0077)) goto failed;
    const char *files[] = {"data.mdb", "lock.mdb", "node.lock"};
    for (unsigned i = 0; i < sizeof files / sizeof *files; i++) {
        if (fstatat(directory_fd, files[i], &st, AT_SYMLINK_NOFOLLOW)) {
            if (errno != ENOENT) goto failed;
        } else if (!S_ISREG(st.st_mode) || st.st_uid != geteuid() || (st.st_mode & 0077)) goto failed;
    }
    locked = openat(directory_fd, "node.lock", O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (locked < 0 || flock(locked, LOCK_EX | LOCK_NB)) goto failed;
    char *end;
    const char *size = getenv("CONSTELLA_DB_MAP_MB");
    unsigned long long megabytes = 32768;
    if (size) {
        errno = 0;
        megabytes = strtoull(size, &end, 10);
        if (errno || !*size || *end || *size == '-' || megabytes < 64 || megabytes > 65536) goto failed;
    }
    if (megabytes > SIZE_MAX / (1024u * 1024u)) goto failed;
    int code = mdb_env_create(&environment);
    if (code) { failure("create environment", code); goto failed; }
    if ((code = mdb_env_set_maxdbs(environment, REC_DATABASES)) ||
        (code = mdb_env_set_maxreaders(environment, 32)) ||
        (code = mdb_env_set_mapsize(environment, (size_t)megabytes * 1024u * 1024u))) {
        failure("configure environment", code); goto failed;
    }
    char path[64];
    snprintf(path, sizeof path, "/proc/self/fd/%d", directory_fd);
    /* Default synchronous commit is mandatory. NOTLS only makes reader slots
     * transaction-owned; it does not weaken flush or transaction durability. */
    code = mdb_env_open(environment, path, MDB_NOTLS, 0600);
    if (code) { failure("open environment", code); goto failed; }
    const char *names[REC_DATABASES] = {"meta", "entries", "ids", "canonical", "accounts", "undo"};
    MDB_txn *tx;
    code = mdb_txn_begin(environment, NULL, 0, &tx);
    if (code) { failure("initialize environment", code); goto failed; }
    for (int i = 0; i < REC_DATABASES; i++) {
        code = mdb_dbi_open(tx, names[i], MDB_CREATE, &databases[i]);
        if (code) { mdb_txn_abort(tx); failure("initialize database", code); goto failed; }
    }
    code = mdb_txn_commit(tx);
    if (code) { failure("commit initialization", code); goto failed; }
    if (fsync(directory_fd)) { failure("sync environment directory", errno); goto failed; }
    return 0;
failed:
    recovery_close();
    return -1;
}

int recovery_begin(void) {
    if (!environment || writing || bad) return -1;
    int code = mdb_txn_begin(environment, NULL, 0, &writing);
    return code ? failure("begin write", code) : 0;
}

int recovery_commit(void) {
    if (!writing || bad) { recovery_abort(); return -1; }
    MDB_txn *tx = writing;
    writing = NULL;
    int code = mdb_txn_commit(tx);
    return code ? failure("commit write", code) : 0;
}

int recovery_get(int database, const void *key, size_t keylen, void *out, size_t *length) {
    if (!environment || bad || database < 0 || database >= REC_DATABASES || !key || !keylen || !length) return -1;
    MDB_txn *tx = writing;
    int code = 0;
    if (!tx && (code = mdb_txn_begin(environment, NULL, MDB_RDONLY, &tx))) return failure("begin read", code);
    MDB_val k = {keylen, (void *)key}, value;
    code = mdb_get(tx, databases[database], &k, &value);
    int result = 1;
    if (code == MDB_NOTFOUND) result = 0;
    else if (code) result = failure("read", code);
    else {
        size_t capacity = *length;
        *length = value.mv_size;
        if (value.mv_size > capacity || (value.mv_size && !out)) result = -2;
        else if (value.mv_size) memcpy(out, value.mv_data, value.mv_size);
    }
    if (!writing) mdb_txn_abort(tx);
    return result;
}

int recovery_put(int database, const void *key, size_t keylen, const void *value, size_t length, int unique) {
    if (!writing || bad || database < 0 || database >= REC_DATABASES) return -1;
    MDB_val k = {keylen, (void *)key}, v = {length, (void *)value};
    int code = mdb_put(writing, databases[database], &k, &v, unique ? MDB_NOOVERWRITE : 0);
    return code ? failure("write", code) : 0;
}

int recovery_delete(int database, const void *key, size_t keylen) {
    if (!writing || bad || database < 0 || database >= REC_DATABASES) return -1;
    MDB_val k = {keylen, (void *)key};
    int code = mdb_del(writing, databases[database], &k, NULL);
    return code && code != MDB_NOTFOUND ? failure("delete", code) : 0;
}

int recovery_each(int database, int (*visit)(const void *, size_t, const void *, size_t, void *), void *context) {
    if (!environment || bad || writing || database < 0 || database >= REC_DATABASES) return -1;
    MDB_txn *tx;
    int code = mdb_txn_begin(environment, NULL, MDB_RDONLY, &tx);
    if (code) return failure("begin scan", code);
    MDB_cursor *cursor;
    code = mdb_cursor_open(tx, databases[database], &cursor);
    if (code) { mdb_txn_abort(tx); return failure("open scan", code); }
    MDB_val k, v;
    int result = 0;
    for (code = mdb_cursor_get(cursor, &k, &v, MDB_FIRST); !code; code = mdb_cursor_get(cursor, &k, &v, MDB_NEXT)) {
        if (visit(k.mv_data, k.mv_size, v.mv_data, v.mv_size, context)) { result = -1; break; }
    }
    if (code && code != MDB_NOTFOUND) result = failure("scan", code);
    mdb_cursor_close(cursor);
    mdb_txn_abort(tx);
    return result;
}

int recovery_count(int database, size_t *count) {
    if (!environment || bad || database < 0 || database >= REC_DATABASES || !count) return -1;
    MDB_txn *tx = writing;
    int code;
    if (!tx && (code = mdb_txn_begin(environment, NULL, MDB_RDONLY, &tx))) return failure("begin count", code);
    MDB_stat stat;
    code = mdb_stat(tx, databases[database], &stat);
    if (!writing) mdb_txn_abort(tx);
    if (code) return failure("count", code);
    *count = stat.ms_entries;
    return 0;
}
#endif
