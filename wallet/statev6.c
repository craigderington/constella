/* M6 offline wallet interop. No resolver, key files, peers or caller-selected signing. */
#include "share.h"
#include "util.h"
#include "vendor/monocypher.h"
#include <stdio.h>
#include <string.h>

#if CONSTELLA_NETWORK == 7
#define REVIEW_NETWORK "mainnet-v7"
_Static_assert(SHARE_VERSION == 7 && BLOCK_K == 6 && GENESIS_BITS == 384 &&
               GENESIS_TIME == 1798761600ULL && NET_MAGIC == 0x4d375443u &&
               NETWORK_MARKER == 9 && SHARE_SIZE == 156 && SHARE_HDR == 148,
               "unexpected January review profile");
#else
#define REVIEW_NETWORK "statev6"
_Static_assert(CONSTELLA_NETWORK == 6 && SHARE_VERSION == 6 && BLOCK_K == 6 &&
               GENESIS_BITS == 384 && GENESIS_TIME == 1798761600ULL &&
               NET_MAGIC == 0x4d365443u && NETWORK_MARKER == 8 &&
               SHARE_SIZE == 156 && SHARE_HDR == 148, "unexpected statev6 profile");
#endif

static int fail(void) {
    puts("{\"ok\":false,\"error\":\"Invalid offline statev6 fixture or unsupported operation\"}");
    return 1;
}

/* This published test seed and transaction never represent a funded wallet. */
static int fixture(tx_t *tx) {
    uint8_t seed[32] = {0x42}, sk[64], tag[8];
    crypto_eddsa_key_pair(sk, tx->from, seed);
    memset(tx->to, 0xbb, sizeof tx->to);
    tx->amount = 100000000;
    tx->fee = 100000;
    tx->nonce = 0;
    /* Same message and public key, previously used v5 signing domains. */
    static const struct { unsigned block; uint64_t time; } foreign[] = {
        {5, 1790121600}, {5, 1793577600}, {6, 1795996800}, {6, 1798761600}
    };
    int rejected = 1;
    for (size_t i = 0; i < sizeof foreign / sizeof foreign[0]; i++) {
        tx_chain_tag(tag, 5, foreign[i].block, 384, foreign[i].time);
        tx_sign_with(tx, sk, tag);
        if (tx_check_sig(tx) == 0) rejected = 0;
    }
    tx_chain_tag(tag, SHARE_VERSION == 7 ? 6 : 7, 6, 384, GENESIS_TIME);
    tx_sign_with(tx, sk, tag);
    if (tx_check_sig(tx) == 0) rejected = 0;
    tx_sign(tx, sk);
    crypto_wipe(sk, sizeof sk);
    return rejected;
}

int constella_wallet_main(int argc, char **argv) {
    uint8_t tag[8], hash[32], raw[TX_SIZE];
    char chain[17], id[65], wire[TX_SIZE * 2 + 1];
    tx_chain_id(tag);
    hex_enc(chain, tag, sizeof tag);
    if (argc == 2 && !strcmp(argv[1], "profile")) {
        /* The genesis parent-state sentinel and k are both zero. */
        share_t genesis = {.version = SHARE_VERSION, .time = GENESIS_TIME,
                           .bits = GENESIS_BITS, .rsv = NETWORK_MARKER};
        share_id(hash, &genesis);
        hex_enc(id, hash, sizeof hash);
        printf("{\"ok\":true,\"api\":1,\"network\":\"" REVIEW_NETWORK "\",\"offline_only\":true,"
               "\"chain_id\":\"%s\",\"genesis_id\":\"%s\",\"genesis_time\":%llu,"
               "\"wire_magic\":\"%08x\",\"marker\":%d,\"share_size\":%d,\"protocol_version\":%d}\n",
               chain, id, (unsigned long long)GENESIS_TIME, NET_MAGIC, NETWORK_MARKER,
               SHARE_SIZE, SHARE_VERSION);
        return 0;
    }
    tx_t tx = {0};
    if (argc == 2 && !strcmp(argv[1], "fixture")) {
        if (!fixture(&tx)) return fail();
    } else if (argc == 3 && !strcmp(argv[1], "verify")) {
        if (hex_dec(raw, sizeof raw, argv[2])) return fail();
        tx_deser(&tx, raw);
    } else {
        return fail();
    }
    if (!tx.amount || tx.amount > UINT64_MAX - tx.fee || tx_check_sig(&tx)) return fail();
    tx_ser(raw, &tx);
    tx_id(hash, &tx);
    hex_enc(id, hash, sizeof hash);
    hex_enc(wire, raw, sizeof raw);
    printf("{\"ok\":true,\"offline_only\":true,\"chain_id\":\"%s\",\"id\":\"%s\",\"raw\":\"%s\"}\n",
           chain, id, wire);
    return 0;
}
