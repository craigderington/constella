//go:build statev6

package indexer

import (
	"database/sql"
	"testing"

	"github.com/craigderington/constella/explorer/internal/p2p"
	"github.com/craigderington/constella/explorer/internal/proto"
	"github.com/craigderington/constella/explorer/internal/store"
)

// Closed SQL retains an accepted share for retry and requires no connection.
func TestStateV6IngestionClock(t *testing.T) {
	db, err := sql.Open("postgres", "")
	if err != nil {
		t.Fatal(err)
	}
	db.Close()
	x := New(&store.Store{DB: db}, p2p.New("unused:7043"))
	raw := replayFixture(t)[0]
	for _, now := range []int64{0, proto.GenesisTime - 1} {
		x.onShareAt(t.Context(), raw, now)
		if x.chain.Len() != 1 || x.dirty || len(x.pendingShares) != 0 || x.syncCursor != (proto.Hash{}) {
			t.Fatalf("premature live admission at %d", now)
		}
	}
	x.onShareAt(t.Context(), raw, proto.GenesisTime)
	if x.chain.Tip.Height != 1 || !x.dirty || len(x.pendingShares) != 1 || x.syncCursor != x.chain.Tip.ID {
		t.Fatal("valid first share was not admitted at the activation boundary")
	}
}
