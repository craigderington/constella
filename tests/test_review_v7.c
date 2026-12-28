/* Only profile 8 has a positive proof corpus. Profile 7 must reject it. */
#include "chain.h"
#include "ledger.h"
#include "recovery.h"
#include "util.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

_Static_assert(SHARE_VERSION == 7 && SHARE_SIZE == 156 && SHARE_HDR == 148,
               "unexpected January layout");
_Static_assert(sizeof(ledger_claims_t) == 8, "narrow claim count");

int main(int argc, char **argv) {
    assert(argc == 3);
    int init = chain_init(argv[1], NULL);
    if (!strcmp(argv[2], "foreign")) {
        assert(init != 0);
        return 0;
    }
    assert(!init);
    int fixture = CONSTELLA_NETWORK == 8;
    int restart = !strcmp(argv[2], "restart");
    assert(chain_count() == (restart && fixture ? 30 : 1));
    uint8_t raw[29][SHARE_SIZE + 4], missing[32], root[32];
    FILE *f = fopen("tests/fixtures/sync-fork.fixture-v7", "rb");
    assert(f);
    for (int i = 0; i < 29; i++) {
        assert(fgetc(f) == sizeof raw[i] && fgetc(f) == 0);
        assert(fread(raw[i], 1, sizeof raw[i], f) == sizeof raw[i]);
    }
    assert(fgetc(f) == EOF && !ferror(f));
    fclose(f);
    const int64_t t = GENESIS_TIME;
    if (!restart) {
        for (int i = 0; i < 2; i++) {
            assert(chain_submit_live(raw[i], sizeof raw[i], missing, -1) == CH_INVALID);
            assert(chain_submit_live(raw[i], sizeof raw[i], missing, 0) == CH_INVALID);
            assert(chain_submit_live(raw[i], sizeof raw[i], missing, t-1) == CH_INVALID);
            assert(chain_count() == 1 && !chain_orphans());
        }
        if (fixture) {
            assert(chain_submit_live(raw[1], sizeof raw[1], missing, t) == CH_ORPHAN);
            assert(chain_submit_live(raw[0], sizeof raw[0], missing, t) == CH_TIP);
            assert(chain_count() == 3 && !chain_orphans());
            for (int i = 2; i < 29; ++i)
                assert(chain_submit_live(raw[i], sizeof raw[i], missing, t+1) ==
                       (i == 28 ? CH_ACCEPT : CH_TIP));
        }
    }
    if (!fixture) {
        for (int i = 0; i < 29; ++i) {
            assert(chain_submit_live(raw[i], sizeof raw[i], missing, t) == CH_INVALID);
            assert(chain_submit(raw[i], sizeof raw[i], missing, 0) == CH_INVALID);
        }
        assert(chain_count() == 1 && !chain_orphans());
    }
    assert(chain_count() == (fixture ? 30 : 1));
    assert(!chain_parent_checkpoint(chain_tip(), root));
    char pin[65];
    hex_enc(pin, root, sizeof root);
    puts(pin);
    recovery_close();
    return 0;
}
