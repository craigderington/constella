//go:build statev6

package consensus

import (
	"bytes"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"maps"
	"os"
	"reflect"
	"testing"

	"github.com/craigderington/constella/explorer/internal/proto"
)

// Synthetic accounting only. The separate fork test exercises proof,
// signature and parent validation through Chain.AddAt with actual wire data.
func checkpointFixture(parent *Node, root proto.Hash) *Node {
	h := parent.Height + 1
	n := accountingNode(parent, uint64(h), proto.MaxSci)
	m := n.Msg
	m.Share.Version, m.Share.Rsv = proto.ShareVersion, proto.NetworkMarker
	m.Share.Time, m.Share.ParentState = proto.GenesisTime+uint64(h), root
	if h == 3 {
		m.Txs = []proto.Tx{{From: proto.Hash{1}, To: proto.Hash{9}, Amount: 10, Fee: 1}}
	}
	m.Share.TxRoot = proto.ShareRoot(m.Txs, m.Claims)
	m.Raw = binary.LittleEndian.AppendUint16(m.Share.Bytes(), uint16(len(m.Txs)))
	for i := range m.Txs {
		m.Raw = append(m.Raw, m.Txs[i].Bytes()...)
	}
	m.Raw = binary.LittleEndian.AppendUint16(m.Raw, uint16(len(m.Claims)))
	for i := range m.Claims {
		m.Raw = append(m.Raw, m.Claims[i].Bytes()...)
	}
	n.ID = m.Share.ID()
	return n
}

func TestStateV6IncrementalWindowAndColdReplay(t *testing.T) {
	c := NewChain()
	value, err := ParentCheckpoint(c.Genesis)
	if err != nil {
		t.Fatal(err)
	}
	path := []*Node{c.Genesis}
	for h := 1; h <= 780; h++ {
		n := checkpointFixture(c.Tip, value)
		// Once hot, even an epoch expiry must not fetch older ancestry.
		prior := c.parentState
		grandparent := c.Tip.Parent
		c.Tip.Parent = nil
		publish, err := c.planV6(n, true)
		c.Tip.Parent = grandparent
		if err != nil || publish == nil {
			t.Fatalf("stage height %d: %v", h, err)
		}
		c.Tip = n
		publish()
		path = append(path, n)
		s := c.parentState
		if s == nil || (prior != nil && s != prior) || s.acc.Tip().ID != n.ID {
			t.Fatalf("lost canonical cache at %d", h)
		}
		value = s.value
		context := h + 1 - int(contextStart(n.Height))
		records := 1 + context + len(s.acc.Ledger().Accounts)
		if len(s.nodes) != 2*records-1 || context > proto.SciWindow+proto.SciEpoch-1 ||
			len(s.acc.window) > max(proto.SciWindow, proto.PPLNSN) {
			t.Fatalf("retained expired state at %d: %d nodes, %d records", h, len(s.nodes), records)
		}
		for _, entry := range s.acc.window {
			if entry.node.Parent != nil || entry.node.history != nil ||
				entry.node.Msg == path[entry.node.Height].Msg {
				t.Fatal("cached state retains or aliases history")
			}
		}
		switch h {
		case 1, 3, 255, 256, 257, 511, 512, 513, 767, 768, 769, 780:
			want, err := ParentCheckpoint(n)
			if err != nil || want != value {
				t.Fatalf("height %d: incremental %x, reference %x, err %v", h, value, want, err)
			}
			assertAccounting(t, s.acc.Ledger(), Build(path))
		}
	}
	if l := c.parentState.acc.Ledger(); l.Txs != 1 || l.SciClaims == 0 || l.SciPaid == 0 {
		t.Fatal("fixture did not exercise payment and science accounting")
	}

	// Force a cold replay over multiple batches. A malformed ancestor must
	// be a storage error, never attributed to the newly submitted share.
	c.parentState = nil
	next := checkpointFixture(c.Tip, value)
	path[33].Msg.Raw[0] ^= 1
	if _, err := c.planV6(next, true); err == nil || errors.Is(err, ErrInvalid) || c.parentState != nil {
		t.Fatal("cold replay accepted malformed local history or blamed the peer")
	}
	path[33].Msg.Raw[0] ^= 1
	publish, err := c.planV6(next, true)
	if err != nil {
		t.Fatal(err)
	}
	publish()
	want, err := ParentCheckpoint(next)
	if err != nil || c.parentState.value != want {
		t.Fatal("cold continuation disagrees with reference", err)
	}
	history := &checkpointHistory{path: path}
	c.parentState, c.history = nil, history
	publish, err = c.planV6(next, true)
	if err != nil {
		t.Fatal(err)
	}
	publish()
	if c.parentState.value != want || history.batches != (len(path)-2)/LedgerBatch+1 {
		t.Fatal("bounded canonical recovery disagrees with reference")
	}
	c.parentState = nil
	history.path = history.path[:len(path)-1]
	if _, err := c.planV6(next, true); err == nil || errors.Is(err, ErrInvalid) || c.parentState != nil {
		t.Fatal("accepted incomplete canonical recovery or blamed the peer")
	}
}

type checkpointHistory struct {
	History
	path    []*Node
	batches int
}

func (h *checkpointHistory) Canonical(start uint32, limit int) ([]*Node, error) {
	if limit < 1 || limit > LedgerBatch {
		return nil, errors.New("unbounded history batch")
	}
	h.batches++
	return h.path[start:min(int(start)+limit, len(h.path))], nil
}

type rejectInsert struct {
	History
	fail bool
}

func (*rejectInsert) Initialize(proto.Hash) error      { return nil }
func (*rejectInsert) Lookup(proto.Hash) (*Node, error) { return nil, nil }
func (*rejectInsert) Err() error                       { return nil }
func (h *rejectInsert) Insert(*Node, bool) error {
	if h.fail {
		return errors.New("injected history insert failure")
	}
	return nil
}

func TestStateV6CheckpointPublicationAfterHistoryCommit(t *testing.T) {
	raw, err := os.ReadFile("../../../tests/fixtures/state-v6.hex")
	if err != nil {
		t.Fatal(err)
	}
	h := &rejectInsert{}
	c, err := NewDiskChain(h, 8)
	if err != nil {
		t.Fatal(err)
	}
	lines := bytes.Fields(raw)
	for _, index := range []int{0, 1, 3, 5} {
		wire, err := hex.DecodeString(string(lines[index]))
		if err != nil {
			t.Fatal(err)
		}
		msg, err := proto.ParseMsg(wire)
		if err != nil {
			t.Fatal(err)
		}
		tip, cached, count := c.Tip, c.parentState, c.Len()
		var nodes checkpointMap
		var value proto.Hash
		if cached != nil {
			nodes, value = maps.Clone(cached.nodes), cached.value
		}
		h.fail = true
		if _, _, err := c.AddAt(msg, 0); err == nil || errors.Is(err, ErrInvalid) {
			t.Fatalf("vector %d: history failure not propagated: %v", index, err)
		}
		if c.Tip != tip || c.Len() != count || c.parentState != cached || cached != nil &&
			(cached.value != value || cached.acc.Tip().ID != tip.ID || !reflect.DeepEqual(nodes, cached.nodes)) {
			t.Fatal("speculative update leaked into preferred checkpoint")
		}
		h.fail = false
		if _, _, err := c.AddAt(msg, 0); err != nil {
			t.Fatal(err)
		}
		want, err := ParentCheckpoint(c.Tip)
		if err != nil || c.parentState.value != want {
			t.Fatalf("vector %d retry: checkpoint mismatch: %v", index, err)
		}
		if index == 1 && (c.Tip != tip || c.parentState != cached || cached.value != value) {
			t.Fatal("weaker sibling replaced the preferred checkpoint")
		}
		if index == 3 && (c.Tip.ID != msg.Share.ID() || c.parentState == cached) {
			t.Fatal("winning fork did not replace the preferred checkpoint")
		}
	}
}
