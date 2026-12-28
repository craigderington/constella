//go:build statev6 || protocolv7

package p2p

import (
	"encoding/hex"
	"encoding/json"
	"os"
	"testing"

	"github.com/craigderington/constella/explorer/internal/proto"
)

// tests/network_probe.c info, compiled with CONSTELLA_NETWORK=6 and the
// state_tree and state_commitment sources. Only public fixture inputs are used.
func TestParentStateNetworkBoundary(t *testing.T) {
	active := networkVector(t)
	genesis := proto.Genesis()
	id := genesis.ID()
	if active["chain_id"] != proto.ChainIDHex() || active["genesis"] != hex.EncodeToString(genesis.Bytes()) ||
		active["genesis_id"] != hex.EncodeToString(id[:]) {
		t.Fatal("C and Go disagree on the development chain or genesis")
	}
	raw, err := os.ReadFile("../../../tests/fixtures/network-profiles.json")
	if err != nil {
		t.Fatal(err)
	}
	var foreign map[string]struct {
		Pub, Signature, Transcript, Transaction string
	}
	if err := json.Unmarshal(raw, &foreign); err != nil {
		t.Fatal(err)
	}
	for _, file := range []string{"network-state-v6.json", "network-v7.json"} {
		b, err := os.ReadFile("../../../tests/fixtures/" + file)
		if err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(b, &foreign); err != nil {
			t.Fatal(err)
		}
	}
	delete(foreign, proto.NetworkHeader)
	if len(foreign) != 8 {
		t.Fatal("missing historical network vectors")
	}
	for name, v := range foreign {
		t.Run(name, func(t *testing.T) {
			pk, sig := unhex(t, v.Pub), unhex(t, v.Signature)
			if v.Pub != active["pub"] || !eddsaVerify(pk, sig, unhex(t, v.Transcript)) {
				t.Fatal("foreign C fixture must be valid for the same public key")
			}
			if eddsaVerify(pk, sig, unhex(t, active["transcript"])) ||
				eddsaVerify(pk, unhex(t, active["signature"]), unhex(t, v.Transcript)) {
				t.Fatal("accepted a handshake signature across networks")
			}
			wire := unhex(t, v.Transaction)
			if len(wire) != proto.TxSize {
				t.Fatal("malformed foreign transaction fixture")
			}
			tx := proto.ParseTx(wire)
			if tx.CheckSignature() {
				t.Fatal("accepted a foreign C transaction")
			}
		})
	}
}
