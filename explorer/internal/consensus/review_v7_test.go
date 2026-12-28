//go:build protocolv7

package consensus

import (
	"encoding/binary"
	"encoding/hex"
	"errors"
	"os"
	"testing"

	"github.com/craigderington/constella/explorer/internal/proto"
)

func TestV7LaunchBoundaryAndCrossReplay(t *testing.T) {
	c := NewChain()
	raw, err := os.ReadFile("../../../tests/fixtures/sync-fork.fixture-v7")
	if err != nil {
		t.Fatal(err)
	}
	var msgs []*proto.Msg
	for len(raw) > 0 {
		if len(raw) < 2 || int(binary.LittleEndian.Uint16(raw)) != proto.ShareSize+4 || len(raw) < proto.ShareSize+6 {
			t.Fatal("broken fixture")
		}
		m, err := proto.ParseMsg(raw[2 : proto.ShareSize+6])
		if err != nil {
			t.Fatal(err)
		}
		msgs = append(msgs, m)
		raw = raw[proto.ShareSize+6:]
	}
	if len(msgs) != 29 {
		t.Fatal("incomplete proof fixture")
	}
	const start = proto.GenesisTime
	for _, m := range msgs[:2] {
		for _, now := range []int64{-1, 0, start - 1} {
			if _, _, err := c.AddLiveAt(m, now); !errors.Is(err, ErrInvalid) || c.Len() != 1 || c.OrphanCount() != 0 {
				t.Fatalf("premature live admission at %d", now)
			}
		}
	}
	// Exercise the actual timestamp guard separately from proof validation.
	m := *msgs[0]
	m.Share.Version, m.Share.Rsv = proto.ShareVersion, proto.NetworkMarker
	m.Share.Prev = c.Genesis.ID
	m.Share.ParentState, err = ParentCheckpoint(c.Genesis)
	if err != nil {
		t.Fatal(err)
	}
	for _, delta := range []int64{-1, 0, 1} {
		m.Share.Time = uint64(start + delta)
		m.Raw = append(m.Share.Bytes(), 0, 0, 0, 0)
		for _, now := range []int64{0, start - 1, start, start + 1} {
			_, err := prepareV6(&m, now)
			if (err == nil) != (delta >= 0 && (now == 0 || now >= start)) {
				t.Fatalf("time gate: delta %d now %d: %v", delta, now, err)
			}
		}
	}
	want := "73a7f49dccb89c876591300dd180ccf17f83a4c714d01726e7e7023223386b94"
	if proto.NetworkHeader == "network_fixture_v7.h" {
		if _, missing, err := c.AddLiveAt(msgs[1], start); err != nil || missing == nil || c.OrphanCount() != 1 {
			t.Fatal("expected a valid orphan at T")
		}
		if _, _, err := c.AddLiveAt(msgs[0], start); err != nil || c.Len() != 3 || c.OrphanCount() != 0 {
			t.Fatalf("parent at T failed: %v", err)
		}
		for _, m := range msgs[2:] {
			if _, missing, err := c.AddLiveAt(m, start+1); err != nil || missing != nil {
				t.Fatalf("proof replay failed: %v", err)
			}
		}
		want = "db45974c1ab285fb70ccbdb55d27ba424cad19648e95329decfc4c268a87e7b9"
	} else {
		for _, m := range msgs {
			if _, _, err := c.AddAt(m, 0); !errors.Is(err, ErrInvalid) || c.Len() != 1 || c.OrphanCount() != 0 {
				t.Fatal("foreign history admitted")
			}
		}
	}
	got, err := ParentCheckpoint(c.Tip)
	if err != nil || hex.EncodeToString(got[:]) != want {
		t.Fatalf("checkpoint mismatch: %x, %v", got, err)
	}
	if compiled := os.Getenv("REVIEW_V7_ROOT"); compiled != "" && compiled != want {
		t.Fatal("native checkpoint disagrees")
	}
}
