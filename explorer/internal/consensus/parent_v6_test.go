//go:build statev6

package consensus

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"testing"

	"github.com/craigderington/constella/explorer/internal/proto"
)

func TestStateV6ForkCommitments(t *testing.T) {
	raw, err := os.ReadFile("../../../tests/fixtures/state-v6.hex")
	if err != nil {
		t.Fatal(err)
	}
	var vectors []*proto.Msg
	for _, line := range bytes.Fields(raw) {
		wire, err := hex.DecodeString(string(line))
		if err != nil {
			t.Fatal(err)
		}
		m, err := proto.ParseMsg(wire)
		if err != nil || TupleLen(Candidate(&m.Share)) < proto.ShareK || !bytes.Equal(wire[:proto.ShareSize], m.Share.Bytes()) {
			t.Fatal("invalid proof fixture")
		}
		vectors = append(vectors, m)
	}
	if len(vectors) != 6 {
		t.Fatal("incomplete vectors")
	}
	const target = proto.GenesisTime
	c := NewChain()
	if proto.NetworkName() != "statev6" || hex.EncodeToString(c.Genesis.ID[:]) != "4dd630a479d6cc512cd155644ac61fdc9e0c931aeb6bdaefa2e4a502efc063eb" ||
		c.Genesis.Msg.Share.ParentState != (proto.Hash{}) {
		t.Fatal("incorrect genesis sentinel or identity")
	}
	invalid := func(i int, now int64) {
		t.Helper()
		count, orphans, tip := c.Len(), c.OrphanCount(), c.Tip.ID
		if _, _, err := c.AddAt(vectors[i], now); !errors.Is(err, ErrInvalid) || c.Len() != count || c.OrphanCount() != orphans || c.Tip.ID != tip {
			t.Fatalf("accepted %d or mutated state, err=%v", i, err)
		}
	}
	accept := func(i int, now int64) {
		t.Helper()
		if _, _, err := c.AddAt(vectors[i], now); err != nil {
			t.Fatalf("vector %d: %v", i, err)
		}
	}
	invalid(0, target-1)
	invalid(3, target-1)
	invalid(4, target+1)
	accept(0, target)
	accept(1, target+1)
	if c.Tip.ID != vectors[0].Share.ID() {
		t.Fatal("unexpected winning sibling")
	}
	// The bad proof cites the losing sibling but commits the winning state.
	if root, err := ParentCheckpoint(c.Tip); err != nil || root != vectors[2].Share.ParentState || vectors[2].Share.Prev != vectors[1].Share.ID() {
		t.Fatal("wrong-branch vector changed")
	}
	invalid(2, target)
	accept(3, target)
	accept(5, target)
	check := func() {
		t.Helper()
		got, err := ParentCheckpoint(c.Tip)
		const want = "422054660e703ca5f6b2d34a2da9fdfa51df98d733266273b7585a23cddcc539"
		if err != nil || hex.EncodeToString(got[:]) != want || c.Tip.Height != 3 || c.Len() != 5 || c.OrphanCount() != 0 {
			t.Fatalf("state %x height %d, err=%v", got, c.Tip.Height, err)
		}
		if native := os.Getenv("STATE_V6_EXPECTED"); native != "" && native != want {
			t.Fatalf("C checkpoint differs: %s", native)
		}
	}
	check()
	c = NewChain()
	for _, i := range []int{2, 3, 5, 0, 1} {
		accept(i, target)
	}
	check()
	c = NewChain()
	for _, i := range []int{0, 1, 3, 5} {
		accept(i, 0)
	}
	check()
	// No externally supplied raw slices may mutate previously accepted history.
	vectors[5].Raw[0] ^= 1
	check()
	if _, _, err := NewChain().AddAt(vectors[5], target); !errors.Is(err, ErrInvalid) {
		t.Fatal("inconsistent header/raw accepted")
	}
}

func TestStateV6WalletInclusion(t *testing.T) {
	raw, err := os.ReadFile("../../../tests/fixtures/state-v6-wallet.hex")
	if err != nil {
		t.Fatal(err)
	}
	fixture, err := os.ReadFile("../../../tests/fixtures/statev6-fixture.json")
	if err != nil {
		t.Fatal(err)
	}
	var wallet struct{ Raw string }
	if err := json.Unmarshal(fixture, &wallet); err != nil {
		t.Fatal(err)
	}
	c := NewChain()
	for i, line := range bytes.Fields(raw) {
		wire, err := hex.DecodeString(string(line))
		if err != nil {
			t.Fatal(err)
		}
		m, err := proto.ParseMsg(wire)
		if err != nil {
			t.Fatal(err)
		}
		if i == 0 {
			if len(m.Txs) != 1 || !m.Txs[0].CheckSignature() || hex.EncodeToString(m.Txs[0].Bytes()) != wallet.Raw {
				t.Fatal("missing wallet transaction")
			}
			wire[proto.ShareSize+2+88] ^= 1
			changed, err := proto.ParseMsg(wire)
			if err != nil {
				t.Fatal(err)
			}
			if _, _, err := c.AddAt(changed, proto.GenesisTime); !errors.Is(err, ErrInvalid) {
				t.Fatal("accepted changed payment")
			}
		}
		if _, _, err := c.AddAt(m, proto.GenesisTime); err != nil {
			t.Fatal(err)
		}
	}
	path, err := c.Path()
	if err != nil || len(path) != 3 {
		t.Fatal("missing wallet fixture history")
	}
	ledger := Build(path)
	applied, seen := ledger.Applied[TxKey{path[1].ID, 0}]
	if !seen || applied || ledger.Txs != 0 || len(ledger.Accounts) != 2 {
		t.Fatal("unfunded fixture changed accounting")
	}
	root, err := ParentCheckpoint(c.Tip)
	if err != nil {
		t.Fatal(err)
	}
	if native := os.Getenv("STATE_V6_WALLET"); native != "" && hex.EncodeToString(root[:]) != native {
		t.Fatalf("wallet checkpoint differs: Go %x C %s", root, native)
	}
}
