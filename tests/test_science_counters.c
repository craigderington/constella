/* Offline accounting only. Synthetic entries skip proof admission. Seed a
 * prior tally in private temporary stores rather than generating millions
 * of blocks, then exercise real payouts, journals, snapshots and forks. */
#include <assert.h>
#include "../src/chain.c"
#include "../src/ledger.c"

#define CAPACITY (64u << 20)
enum { WINDOW = SCI_WINDOW * SHARE_MAX_SCI };
_Static_assert(WINDOW == 512 && SHARE_MAX_SCI == 2, "review stress fixture");
#if CONSTELLA_NETWORK == 6
_Static_assert(sizeof(ledger_claims_t) == 8 && REC_LEDGER_BYTES == 144 && REC_UNDO_HEAD == 88,
               "wide ledger and undo");
#else
_Static_assert(sizeof(ledger_claims_t) == 4 && REC_LEDGER_BYTES == 140 && REC_UNDO_HEAD == 84,
               "legacy ledger and undo");
#endif

static int append_share(int parent, int block) {
    entry_t prior; assert(!chain_header(parent, &prior));
    int index = chain_count();
    sci_t claims[2] = {{2u * index, SCI_G_MIN}, {2u * index + 1, SCI_G_MIN + 8}};
    entry_t entry = {.parent = parent, .height = prior.height + 1, .work = prior.work + 1,
                     .tlen = block ? BLOCK_K : SHARE_K, .nsci = 2, .sci = claims};
    entry.s = (share_t){.version = SHARE_VERSION, .height = entry.height, .rsv = NETWORK_MARKER,
                        .bits = GENESIS_BITS, .time = GENESIS_TIME + (unsigned)index, .miner = {1}};
    memcpy(entry.s.prev, prior.id, 32);
#if SHARE_VERSION == 6
    entry.s.parent_state[0] = 1; /* Accounting fixture, never a protocol proof. */
#endif
    assert(!share_root(entry.s.tx_root, NULL, 0, claims, 2));
    share_id(entry.id, &entry.s);
    uint8_t raw[SHARE_MSG_MAX];
    size_t length = share_msg(raw, sizeof raw, &entry.s, NULL, 0, claims, 2);
    assert(length && !save_entry(&entry, raw, length, 1));
    return index;
}

static void seed_totals(ledger_t *ram, ledger_t *disk, ledger_claims_t count) {
    uint8_t record[REC_LEDGER_BYTES];
    ram->sci_claims = disk->sci_claims = count;
    assert(!encode_ledger(record, ram, ram->cache->root));
#if CONSTELLA_NETWORK == 6
    assert(!memcmp(record, "LED2", 4) && recovery_read64(record + 72) == count);
    assert(!memcmp(record + 80, ram->cache->root, 32));
#else
    assert(!memcmp(record, "LED1", 4) && recovery_key_read(record + 72) == count);
    assert(!memcmp(record + 76, ram->cache->root, 32));
#endif
    assert(!recovery_begin() && !recovery_put(REC_META, "ledger", 6, record, sizeof record, 0));
    assert(!recovery_commit());
    ledger_disk *d = disk->disk;
    assert(!state_db_begin(d->db, 1) && !disk_write_totals(disk) && !disk_pack_meta(disk, d->meta));
    assert(!state_db_blob_put(d->db, "C", 1, d->meta, sizeof d->meta, 0) && !state_db_commit(d->db));
}

static void sync_pair(ledger_t *ram, ledger_t *disk, uint64_t expected) {
    assert(!ledger_sync(ram) && !ledger_sync(disk));
    assert(ledger_tip(ram) == chain_tip() && ledger_tip(disk) == chain_tip());
    assert(ram->sci_claims == expected && disk->sci_claims == expected);
    assert(ram->blocks == disk->blocks && ram->escrow == disk->escrow && ram->sci_paid == disk->sci_paid);
    acct_t a, b; uint8_t miner[32] = {1};
    assert(ledger_read_account(ram, miner, &a) == 1 && ledger_read_account(disk, miner, &b) == 1);
    assert(a.amt == b.amt && a.shares == b.shares && a.nonce == b.nonce);
}

int main(void) {
    char root[] = "/tmp/constella-counters-XXXXXX";
    assert(mkdtemp(root) && !chdir(root) && !mkdir("ledger", 0700));
    assert(!chain_init(".", NULL));
    ledger_t ram = {0}, disk = {0};
    assert(!ledger_disk_open(&disk, "ledger", CAPACITY));
    for (int h = 1; h < SCI_WINDOW; ++h) append_share(chain_tip(), 0);
    sync_pair(&ram, &disk, 0);

    /* Adjacent reward blocks count 510 of the same claims again. */
#if CONSTELLA_NETWORK == 6
    const uint64_t first = (uint64_t)UINT32_MAX + 1;
#else
    const uint64_t first = UINT32_MAX - WINDOW;
#endif
    seed_totals(&ram, &disk, (ledger_claims_t)(first - WINDOW));
    int parent = append_share(chain_tip(), 1);
    sync_pair(&ram, &disk, first);
    ledger_t replay = {.sci_claims = LEDGER_CLAIMS_MAX - WINDOW + 1};
    assert(ledger_build(&replay) == -1 && replay.sci_claims == LEDGER_CLAIMS_MAX - WINDOW + 1);
    ledger_free(&replay);
    int child = append_share(parent, 1);
    sync_pair(&ram, &disk, first + WINDOW);
    int *branch, length = chain_path(&branch);
    assert(length == SCI_WINDOW + 2);
    ledger_undo *undo = read_undo(child);
    assert(undo && undo->sci_claims == first); undo_free(undo);

    /* Reopen both stores without any cached totals or journals. */
    ledger_free(&ram); ledger_free(&disk); recovery_close();
    assert(!chain_init(".", NULL) && !ledger_disk_open(&disk, "ledger", CAPACITY));
    sync_pair(&ram, &disk, first + WINDOW);
    state_snapshot_info info;
    assert(!ledger_snapshot_export(&disk, "checkpoint", CAPACITY));
    assert(!state_snapshot_check("checkpoint", &info, CAPACITY, 2));
    assert(info.totals.sci_claims == first + WINDOW);
    append_share(parent, 0);
    sync_pair(&ram, &disk, first);
    replay.sci_claims = (ledger_claims_t)(first - WINDOW);
    assert(!ledger_build_path(&replay, branch, length));
    assert(replay.sci_claims == first + WINDOW && replay.blocks == 2 && ram.blocks == 1);
    ledger_free(&replay);

    /* Exact maximum is valid. The next block must roll back atomically. */
    seed_totals(&ram, &disk, LEDGER_CLAIMS_MAX - WINDOW);
    int previous = append_share(chain_tip(), 1);
    sync_pair(&ram, &disk, LEDGER_CLAIMS_MAX);
    uint8_t before[32], after[32], checkpoint[32]; uint64_t accounts;
    assert(!ledger_disk_root(&disk, before, checkpoint, &accounts));
    append_share(previous, 1);
    assert(ledger_sync(&ram) == -1 && ledger_sync(&disk) == -1);
    assert(ledger_tip(&ram) == previous && ledger_tip(&disk) == previous);
    assert(ram.sci_claims == LEDGER_CLAIMS_MAX && disk.sci_claims == LEDGER_CLAIMS_MAX);
    assert(!ledger_disk_root(&disk, after, checkpoint, &accounts) && !memcmp(before, after, 32));
    append_share(previous, 0);
    sync_pair(&ram, &disk, LEDGER_CLAIMS_MAX);

    ledger_free(&ram); ledger_free(&disk); recovery_close();
    assert(!unlink("checkpoint") && !unlink("ledger/data.mdb") && !unlink("ledger/lock.mdb") && !rmdir("ledger"));
    assert(!unlink("state.lmdb/data.mdb") && !unlink("state.lmdb/lock.mdb") && !unlink("state.lmdb/node.lock"));
#if SHARE_VERSION == 6
    assert(!unlink("validation-v6/data.mdb") && !unlink("validation-v6/lock.mdb") && !rmdir("validation-v6"));
#endif
    assert(!rmdir("state.lmdb") && !chdir("/") && !rmdir(root));
    printf("profile %d: %zu-bit payout counter, replay, restart, snapshot, undo and overflow passed\n",
           CONSTELLA_NETWORK, 8 * sizeof(ledger_claims_t));
    return 0;
}
