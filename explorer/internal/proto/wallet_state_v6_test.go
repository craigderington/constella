package proto

import (
	"encoding/hex"
	"encoding/json"
	"os"
	"testing"
)

func TestOfflineWalletStateV6(t *testing.T) {
	b, err := os.ReadFile("../../../tests/fixtures/statev6-fixture.json")
	if err != nil {
		t.Fatal(err)
	}
	var v struct {
		ID    string
		Raw   string
		Chain string `json:"chain_id"`
	}
	if err = json.Unmarshal(b, &v); err != nil {
		t.Fatal(err)
	}
	raw, err := hex.DecodeString(v.Raw)
	if err != nil || len(raw) != TxSize {
		t.Fatal("invalid wallet fixture")
	}
	tx := ParseTx(raw)
	id := tx.ID()
	if hex.EncodeToString(id[:]) != v.ID || v.Chain != "36f50d32d358c7c1" || tx.CheckSignature() != (ShareVersion == 6 && ChainIDHex() == v.Chain) {
		t.Fatal("wallet fixture ID or chain crossing")
	}
	tx.Nonce++
	if tx.CheckSignature() {
		t.Fatal("changed signed payload accepted")
	}
}
