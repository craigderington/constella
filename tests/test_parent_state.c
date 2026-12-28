/* Real, fixed proof vectors. No mining, peers, clocks, or production files. */
#include <assert.h>
#include "chain.h"
#include "ledger.h"
#if CONSTELLA_STATE_LEDGER
#include "recovery.h"
static ledger_t disk;
static void check_disk(void) {
    uint8_t map[32], computed[32], actual[32];
    uint64_t accounts;
    assert(!ledger_sync(&disk));
    assert(!ledger_disk_root(&disk, map, actual, &accounts));
    assert(!chain_parent_checkpoint(chain_tip(), computed));
    assert(!memcmp(computed, actual, 32));
}
#else
static void check_disk(void) {}
#endif
#include <stdio.h>
#include <stdlib.h>

_Static_assert(SHARE_VERSION == 6 && SHARE_HDR == 148 && SHARE_SIZE == 156, "dev wire format");
enum { LEN = SHARE_SIZE + 4 };
static uint8_t data[6][LEN], missing[32];

static int submit(int i, int64_t now) { return chain_submit(data[i], LEN, missing, now); }

int main(int argc, char **argv) {
#if CONSTELLA_STATE_LEDGER
    assert(argc == 4);
#else
    assert(argc == 3);
#endif
    FILE *in = fopen("tests/fixtures/state-v6.hex", "r");
    assert(in);
    for (int i = 0; i < 6; ++i) {
        for (int j = 0; j < LEN; ++j) assert(fscanf(in, "%2hhx", data[i] + j) == 1);
        share_t s;
        assert(!share_deser(&s, data[i]) && share_verify(&s, NULL) >= SHARE_K);
        uint8_t encoded[SHARE_SIZE];
        share_ser(encoded, &s);
        assert(!memcmp(encoded, data[i], SHARE_SIZE));
    }
    fclose(in);
    assert(!chain_init(argv[1], NULL));
#if CONSTELLA_STATE_LEDGER
    assert(!ledger_disk_open(&disk, argv[3], 64u * 1024u * 1024u));
#endif
    check_disk();
    if (!strcmp(argv[2], "wallet")) {
        in = fopen("tests/fixtures/state-v6-wallet.hex", "r");
        assert(in);
        for (int i = 0; i < 2; i++) {
            uint8_t raw[LEN + TX_SIZE];
            size_t len = i ? LEN : sizeof raw;
            for (size_t j = 0; j < len; j++) assert(fscanf(in, "%2hhx", raw + j) == 1);
            if (!i) {
                raw[SHARE_SIZE + 2 + TX_BODY] ^= 1;
                assert(chain_submit(raw, len, missing, GENESIS_TIME) == CH_INVALID);
                raw[SHARE_SIZE + 2 + TX_BODY] ^= 1;
            }
            assert(chain_submit(raw, len, missing, GENESIS_TIME) == CH_TIP);
            check_disk();
        }
        fclose(in);
        ledger_t l = {0};
        assert(!ledger_build(&l));
        /* Correctly signed but unfunded. Inclusion does not transfer funds. */
        assert(!l.txs && l.n == 2 && chain_entry(1)->ntx == 1);
        ledger_free(&l);
    } else if (!strcmp(argv[2], "fresh")) {
        assert(chain_count() == 1);
        /* Reject the old version, recovery marker and a child using the sentinel. */
        uint8_t bad[LEN];
        memcpy(bad, data[0], LEN);
        bad[0] = 5;
        assert(chain_submit(bad, LEN, missing, GENESIS_TIME) == CH_INVALID);
        bad[0] = 6;
        bad[82] = 7;
        assert(chain_submit(bad, LEN, missing, GENESIS_TIME) == CH_INVALID);
        bad[82] = NETWORK_MARKER;
        memset(bad + 116, 0, 32);
        assert(chain_submit(bad, LEN, missing, GENESIS_TIME) == CH_INVALID);
        assert(chain_count() == 1 && !chain_orphans());
        const int64_t early[] = {-1, 0, GENESIS_TIME - 1};
        for (size_t j = 0; j < sizeof early / sizeof early[0]; j++) {
            assert(chain_submit_live(data[0], LEN, missing, early[j]) == CH_INVALID);
            assert(chain_submit_live(data[3], LEN, missing, early[j]) == CH_INVALID);
            assert(chain_count() == 1 && !chain_orphans());
        }
        assert(submit(0, GENESIS_TIME - 1) == CH_INVALID);
        assert(submit(3, GENESIS_TIME - 1) == CH_INVALID && !chain_orphans());
        assert(submit(4, GENESIS_TIME + 1) == CH_INVALID); /* backdated valid work */
        assert(chain_submit_live(data[0], LEN, missing, GENESIS_TIME) == CH_TIP);
        assert(chain_submit_live(data[1], LEN, missing, GENESIS_TIME + 1) == CH_ACCEPT);
        assert(chain_tip() == 1);
        check_disk();
        /* #2 claims the winning state on the losing sibling. Valid work is insufficient. */
        assert(memcmp(data[2]+116, data[3]+116, 32));
        assert(submit(2, GENESIS_TIME) == CH_INVALID && chain_count() == 3);
        assert(submit(3, GENESIS_TIME) == CH_TIP && chain_at_height(1) == 2);
        check_disk();
        assert(submit(5, GENESIS_TIME) == CH_TIP);
    } else if (!strcmp(argv[2], "orphan")) {
        assert(submit(2, GENESIS_TIME) == CH_ORPHAN);
        assert(submit(3, GENESIS_TIME) == CH_ORPHAN);
        assert(submit(5, GENESIS_TIME) == CH_ORPHAN);
        assert(submit(0, GENESIS_TIME) == CH_TIP);
        assert(submit(1, GENESIS_TIME) == CH_ACCEPT);
        assert(!chain_orphans());
    } else assert(!strcmp(argv[2], "restart"));
    if (strcmp(argv[2], "wallet")) {
        assert(chain_count() == 5 && chain_entry(chain_tip())->height == 3);
        assert(submit(2, GENESIS_TIME) == CH_INVALID);
    }
    uint8_t checkpoint[32];
    assert(!chain_parent_checkpoint(chain_tip(), checkpoint));
    for (size_t i = 0; i < sizeof checkpoint; i++) printf("%02x", checkpoint[i]);
    puts("");
    check_disk();
#if CONSTELLA_STATE_LEDGER
    ledger_free(&disk);
    recovery_close();
#endif
    return 0;
}
