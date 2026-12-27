//go:build statev6

package store

import (
	"encoding/hex"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/craigderington/constella/explorer/internal/consensus"
	"github.com/craigderington/constella/explorer/internal/proto"
)

// Exercise the real verified-history writer and SQL ledger independently of
// the full replay oracle. Discard sessions and in-memory state at the fork.
func TestStateV6AuthenticatedForkRestart(t *testing.T) {
	ctx := t.Context()
	db := memoryTestStore(t).DB
	var chain *consensus.Chain
	var ledger *AuthenticatedLedger
	reopen := func() {
		t.Helper()
		if chain != nil {
			if err := chain.Close(); err != nil {
				t.Fatal(err)
			}
			chain = nil
			db.SetMaxIdleConns(0)
			if db.Stats().OpenConnections != 0 {
				t.Fatal("SQL session survived shutdown")
			}
			db.SetMaxIdleConns(4)
		}
		s := &Store{DB: db}
		h, err := s.NewDurableHistory(ctx)
		if err != nil {
			t.Fatal(err)
		}
		chain, err = consensus.NewDiskChain(h, 1)
		if err != nil {
			h.Close()
			t.Fatal(err)
		}
		ledger, err = s.OpenAuthenticated(ctx, chain)
		if err != nil {
			t.Fatal(err)
		}
	}
	defer func() {
		if chain != nil {
			chain.Close()
		}
	}()
	check := func() AuthenticatedState {
		t.Helper()
		got, err := ledger.Checkpoint(ctx)
		if err != nil {
			t.Fatal(err)
		}
		want, err := consensus.ParentCheckpoint(chain.Tip)
		if err != nil || got.Commitment != want || got.Tip != chain.Tip.ID || got.Height != chain.Tip.Height {
			t.Fatalf("height %d: SQL checkpoint %x, replay %x, error %v", chain.Tip.Height, got.Commitment, want, err)
		}
		return got
	}
	reopen()
	before := check()
	raw, err := os.ReadFile("../../../tests/fixtures/state-v6.hex")
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Fields(string(raw))
	if len(lines) != 6 {
		t.Fatalf("expected six private fork vectors, got %d", len(lines))
	}
	var ids [6]proto.Hash
	for i, line := range lines {
		b, err := hex.DecodeString(line)
		if err != nil {
			t.Fatal(err)
		}
		msg, err := proto.ParseMsg(b)
		if err != nil {
			t.Fatal(err)
		}
		ids[i] = msg.Share.ID()
		known := chain.Len()
		added, missing, err := chain.AddAt(msg, 0)
		if i == 2 || i == 4 {
			if !errors.Is(err, consensus.ErrInvalid) || missing != nil || len(added) != 0 ||
				chain.Len() != known || check() != before {
				t.Fatalf("vector %d changed verified history or ledger: %v", i+1, err)
			}
			continue
		}
		if err != nil || missing != nil || len(added) != 1 || added[0].ID != ids[i] {
			t.Fatalf("valid vector %d failed: %v", i+1, err)
		}
		if i == 3 {
			// History committed a new preferred branch. Restart before the
			// ledger has rewound the old one, then account the new branch.
			reopen()
			if chain.Tip.ID != ids[3] || ledger.state != before || before.Tip != ids[0] {
				t.Fatal("recovered the wrong tips on the two sides of the fork")
			}
		}
		if err := ledger.Sync(ctx); err != nil {
			t.Fatal(err)
		}
		before = check()
	}
	reopen()
	if err := ledger.Sync(ctx); err != nil {
		t.Fatal(err)
	}
	got := check()
	const final = "422054660e703ca5f6b2d34a2da9fdfa51df98d733266273b7585a23cddcc539"
	if got != before || got.Height != 3 || got.Tip != ids[5] || chain.Len() != 5 ||
		hex.EncodeToString(got.Commitment[:]) != final {
		t.Fatalf("unexpected recovered fork height %d, known %d, checkpoint %x", got.Height, chain.Len(), got.Commitment)
	}
	for i, id := range ids {
		var stored, canonical int
		err := db.QueryRowContext(ctx, "SELECT count(*),count(*) FILTER (WHERE on_main) FROM shares WHERE id=$1", id[:]).Scan(&stored, &canonical)
		if err != nil || stored != [6]int{1, 1, 0, 1, 0, 1}[i] || canonical != [6]int{0, 1, 0, 1, 0, 1}[i] {
			t.Fatalf("vector %d: stored %d, canonical %d: %v", i+1, stored, canonical, err)
		}
	}
}
