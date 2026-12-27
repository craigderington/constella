/* Offline statev6 reference oracle. Rebuild from the actual parent branch.
 * Never switch the global tip or mutate the live ledger to evaluate a fork.
 * Intentionally full replay, unsuitable for serving or production mining. */
#include "ledger.h"
#include "state_tree.h"
#include "state_commitment.h"

typedef struct {
    uint8_t key[STATE_KEY_BYTES], bytes[STATE_NODE_MAX];
    size_t length;
} parent_cell;
typedef struct { parent_cell *cells; size_t count; } parent_map;

/* The rebuild inserts records only. At most 2N-1 live trie nodes for N keys. */
static parent_cell *parent_slot(parent_map *map, const uint8_t *key) {
    size_t h = 0;
    for (size_t i = 0; i < STATE_KEY_BYTES; ++i) h = h * 257 + key[i];
    for (size_t i = 0; i < map->count; ++i) {
        parent_cell *cell = &map->cells[(h + i) % map->count];
        if (!cell->length || !memcmp(cell->key, key, STATE_KEY_BYTES)) return cell;
    }
    return NULL;
}
static int parent_get(void *ctx, const uint8_t *key, uint8_t *bytes, size_t *length) {
    parent_cell *cell = parent_slot(ctx, key);
    if (!cell || !cell->length) return 0;
    memcpy(bytes, cell->bytes, cell->length);
    *length = cell->length;
    return 1;
}
static int parent_put(void *ctx, const uint8_t *key, const uint8_t *bytes, size_t length) {
    parent_cell *cell = parent_slot(ctx, key);
    if (!cell || !length || length > STATE_NODE_MAX) return -1;
    memcpy(cell->key, key, STATE_KEY_BYTES);
    memcpy(cell->bytes, bytes, length);
    cell->length = length;
    return 0;
}

static int parent_records(state_storage *store, state_checkpoint *cp, int index, const ledger_t *ledger) {
    uint8_t logical[32] = {0}, key[32], value[32];
    state_ref root;
    state_empty(&root);
    state_totals totals = {ledger->escrow, ledger->txs, ledger->sci_paid, ledger->blocks, ledger->sci_claims};
    if (state_record_key(key, STATE_TOTALS, logical) || state_totals_value(value, &totals) ||
        state_set(store, &root, key, value)) return -1;
    for (int i = 0; i < ledger->n; i++) {
        const acct_t *a = &ledger->a[i];
        if (state_record_key(key, STATE_ACCOUNT, a->addr) ||
            state_account_value(value, a->addr, a->amt, a->nonce, a->shares) ||
            state_set(store, &root, key, value)) return -1;
    }
    uint64_t context = cp->records - cp->accounts - 1;
    for (uint64_t i = 0; i < context; i++) {
        uint8_t raw[SHARE_MSG_MAX];
        entry_t e;
        size_t length = chain_msg(index, raw, sizeof raw);
        if (!length || chain_header(index, &e) || e.height != cp->height - i) return -1;
        for (unsigned j = 0; j < 4; j++) logical[31 - j] = (uint8_t)(e.height >> (8 * j));
        if (state_record_key(key, STATE_CONTEXT, logical) ||
            state_context_value(value, e.height, e.id, raw, length) ||
            state_set(store, &root, key, value)) return -1;
        index = e.parent;
    }
    return state_root(cp->map_root, &root);
}

int chain_parent_checkpoint(int parent, uint8_t out[32]) {
    entry_t e;
    if (!out || chain_header(parent, &e) || e.height >= INT_MAX ||
        (uint64_t)e.height + 1 > SIZE_MAX / sizeof(int)) return -1;
    state_checkpoint cp = {.height = e.height};
    tx_chain_id(cp.network);
    memcpy(cp.tip, e.id, 32);
    int n = (int)e.height + 1;
    int *path = malloc((size_t)n * sizeof *path);
    if (!path) return -1;
    int index = parent;
    uint8_t want[32];
    memcpy(want, cp.tip, 32);
    for (int i = n - 1; i >= 0; --i) {
        if (chain_header(index, &e) || e.height != (uint32_t)i || memcmp(e.id, want, 32)) {
            free(path);
            return -1;
        }
        path[i] = index;
        memcpy(want, e.s.prev, 32);
        index = e.parent;
    }
    memcpy(cp.genesis, e.id, 32);
    ledger_t ledger = {0};
    int rc = -1;
    if (ledger_build_path(&ledger, path, n)) goto done;
    const uint32_t window = PPLNS_N > SCI_WINDOW ? PPLNS_N : SCI_WINDOW;
    uint32_t lo = cp.height >= window ? (uint32_t)cp.height - window + 1 : 1;
    cp.accounts = (uint64_t)ledger.n;
    cp.records = cp.accounts + 1 + cp.height - sci_epoch(lo);
    if (cp.records > SIZE_MAX / 4 / sizeof(parent_cell)) goto done;
    parent_map map = {.count = (size_t)cp.records * 4};
    map.cells = calloc(map.count, sizeof(parent_cell));
    if (!map.cells) goto done;
    state_storage store = {.context = &map, .get = parent_get, .put = parent_put};
    if (!parent_records(&store, &cp, parent, &ledger)) rc = state_checkpoint_value(out, &cp);
    free(map.cells);
done:
    ledger_free(&ledger);
    return rc;
}
