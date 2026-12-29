//go:build statev6 || (protocolv7 && !fixturev7)

package consensus

import (
	"encoding/binary"
	"encoding/hex"
	"testing"

	"github.com/craigderington/constella/explorer/internal/proto"
)

// Mirror tests/test_state_cursor.c. These are synthetic accounting records,
// never submitted as valid work. The two branches share the first 257 entries.
func TestNativeDeepFork(t *testing.T) {
	build := func(parent *Node, state *branchCheckpoint, first, last, branch int) *Node {
		t.Helper()
		for i := first; i <= last; i++ {
			claims := []proto.Claim{{K: uint64(2 * i), G: proto.SciGMin}, {K: uint64(2*i + 1), G: proto.SciGMin + 8}}
			s := proto.Share{Version: proto.ShareVersion, Rsv: proto.NetworkMarker, Time: proto.GenesisTime + uint64(i),
				Height: parent.Height + 1, Prev: parent.ID, Bits: proto.GenesisBits,
				Miner: proto.Hash{byte(i), byte(i >> 8), byte(branch)}, TxRoot: proto.ShareRoot(nil, claims)}
			s.ParentState = state.value
			raw := binary.LittleEndian.AppendUint16(s.Bytes(), 0)
			raw = binary.LittleEndian.AppendUint16(raw, 2)
			for _, claim := range claims {
				raw = append(raw, claim.Bytes()...)
			}
			msg, err := proto.ParseMsg(raw)
			if err != nil {
				t.Fatal(err)
			}
			n := &Node{Msg: msg, ID: s.ID(), Parent: parent, Height: s.Height, TLen: proto.ShareK}
			if i%127 == 0 {
				n.TLen = proto.BlockK
			}
			apply, err := state.stage(n)
			if err != nil {
				t.Fatalf("entry %d: %v", i, err)
			}
			if err = apply(); err != nil {
				t.Fatal(err)
			}
			parent = n
		}
		return parent
	}
	state, err := genesisCheckpoint()
	if err != nil {
		t.Fatal(err)
	}
	base := build(NewChain().Genesis, state, 1, 257, 1)
	original := build(base, state, 258, 1025, 1)
	other, err := genesisCheckpoint()
	if err != nil {
		t.Fatal(err)
	}
	if err = other.replay(base, base.Height); err != nil {
		t.Fatal(err)
	}
	winner := build(base, other, 1026, 1794, 2)
	pins := map[int][2]string{
		6: {"3057011eeb3962d8d982552ca9599f588b212896a17c65a9c0ed424a2384d051", "7229a016358b8a5d6dc50ead1739a5e0e1b02b410eb9d0d4d3ea29715ee5dd8f"},
		7: {"a22811145c44ec7f690eee5b8bc95e698dfe363f90a1f8b441b3252d5e8c91e7", "54b16eeef2b65331b679cb186de250b22894a29c160afa911e5fe306252fdf4e"},
	}[proto.ShareVersion]
	for _, tc := range []struct {
		tip      *Node
		state    *branchCheckpoint
		expected string
	}{
		{original, state, pins[0]},
		{winner, other, pins[1]},
	} {
		want, err := ParentCheckpoint(tc.tip)
		if err != nil || want != tc.state.value {
			t.Fatal("incremental mismatch", err)
		}
		if hex.EncodeToString(want[:]) != tc.expected {
			t.Errorf("height %d: checkpoint %x", tc.tip.Height, want)
		}
	}
}
