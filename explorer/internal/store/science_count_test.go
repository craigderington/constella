package store

import (
	"bytes"
	"encoding/json"
	"fmt"
	"math"
	"testing"

	"github.com/craigderington/constella/explorer/internal/consensus"
	"github.com/craigderington/constella/explorer/internal/proto"
)

func scienceMeta(n *consensus.Node, l *consensus.Ledger) map[string]string {
	return map[string]string{"network": proto.NetworkName(), "chain_id": proto.ChainIDHex(),
		"tip": fmt.Sprintf("%x", n.ID), "height": fmt.Sprint(n.Height),
		"blocks": fmt.Sprint(l.Blocks), "escrow": fmt.Sprint(l.Escrow), "txs": fmt.Sprint(l.Txs),
		"sci_paid": fmt.Sprint(l.SciPaid), "sci_claims": fmt.Sprint(l.SciClaims)}
}

// Supply checksummed records so malformed counters reach the real decoder.
// The field stays a JSON number in the same position even inside undo.
func TestScienceClaimCounterEncoding(t *testing.T) {
	n := stateNode(consensus.NewChain().Genesis, 1, false, nil, nil)
	meta := scienceMeta(n, &consensus.Ledger{})
	legacy, _, err := encodeRecovery(recoveryUndo{})
	if err != nil || !bytes.Contains(legacy, []byte(`"SciPaid":0,"SciClaims":0,"AccountRoot":`)) {
		t.Fatal("recovery field encoding changed", err)
	}
	auth, _, err := authEncode(authUndo{}, authMaxUndo)
	if err != nil || bytes.Count(auth, []byte(`"Blocks":0,"SciClaims":0}`)) != 2 {
		t.Fatal("authenticated field encoding changed", err)
	}
	for _, tc := range []struct {
		value string
		ok    bool
	}{
		{"4294967295", true},
		{"4294967296", proto.ShareVersion == 6},
		{"18446744073709551615", proto.ShareVersion == 6},
		{"18446744073709551616", false},
		{"-1", false},
	} {
		t.Run(tc.value, func(t *testing.T) {
			inject := func(b []byte) json.RawMessage {
				return bytes.ReplaceAll(b, []byte(`"SciClaims":0`), []byte(`"SciClaims":`+tc.value))
			}
			meta["sci_claims"] = tc.value
			c, err := checkpointFromMeta(meta, proto.Hash{}, 0)
			if (err == nil) != tc.ok {
				t.Fatalf("metadata: %v", err)
			}
			b, sum, err := encodeRecovery(inject(legacy))
			if err != nil {
				t.Fatal(err)
			}
			var old recoveryUndo
			if err := decodeRecovery(b, sum[:], &old); (err == nil) != tc.ok {
				t.Fatalf("durable undo: %v", err)
			}
			body, digest, err := authEncode(inject(auth), authMaxUndo)
			if err != nil {
				t.Fatal(err)
			}
			var u authUndo
			if err := authDecode(body, digest[:], authMaxUndo, &u); (err == nil) != tc.ok {
				t.Fatalf("authenticated undo: %v", err)
			}
			if !tc.ok {
				return
			}
			if fmt.Sprint(c.SciClaims) != tc.value || c.SciClaims != old.Previous.SciClaims ||
				c.SciClaims != u.Before.SciClaims || c.SciClaims != u.After.totals().SciClaims ||
				authMeta(u.After, n, 2)["sci_claims"] != tc.value {
				t.Fatal("counter truncated")
			}
			if b2, sum2, err := encodeRecovery(old); err != nil || !bytes.Equal(b, b2) || sum != sum2 {
				t.Fatal("recovery bytes or checksum changed on round trip")
			}
			if b2, sum2, err := authEncode(u, authMaxUndo); err != nil || !bytes.Equal(body, b2) || digest != sum2 {
				t.Fatal("authenticated bytes or checksum changed on round trip")
			}
			if uint64(c.SciClaims) > math.MaxUint32 {
				truncated := u.Before
				truncated.SciClaims = consensus.ScienceClaimCount(uint32(c.SciClaims))
				if truncated.totalsValue() == u.Before.totalsValue() {
					t.Fatal("authenticated totals ignored high science bits")
				}
			}
		})
	}
}

// A synthetic high-water checkpoint avoids a multi-million-block fixture.
// Exercise append, durable accounting and rollback in a private SQL schema.
func TestScienceClaimCounterSQLUndo(t *testing.T) {
	s := memoryTestStore(t)
	ctx := t.Context()
	history, err := s.NewDurableHistory(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer history.Close()
	g := consensus.NewChain().Genesis
	parent := stateNode(g, 1, false, nil, nil)
	child := stateNode(parent, 2, true, nil, []proto.Claim{{K: 1, G: proto.SciGMin}})
	if err := s.InsertShares(ctx, []*consensus.Node{parent, child}); err != nil {
		t.Fatal(err)
	}
	l := &consensus.Ledger{Accounts: map[proto.Hash]*consensus.Account{},
		SciClaims: ^consensus.ScienceClaimCount(0) - 1}
	meta := scienceMeta(parent, l)
	c, err := checkpointFromMeta(meta, proto.Hash{}, 0)
	if err != nil {
		t.Fatal(err)
	}
	tx, err := s.DB.BeginTx(ctx, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	if err := writeCheckpoint(ctx, tx, c); err != nil {
		t.Fatal(err)
	}
	if err := setMeta(ctx, tx, meta); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
	acc, err := consensus.ResumeAccumulator(parent, l)
	if err != nil {
		t.Fatal(err)
	}
	u, err := acc.Prepare(child)
	if err != nil || u.Delta.SciClaims != ^consensus.ScienceClaimCount(0) {
		t.Fatalf("claim update at limit: %v", err)
	}
	if err := s.ApplyAppend(ctx, u.Base, u.Nodes, u.Delta, scienceMeta(child, u.Delta)); err != nil {
		t.Fatal(err)
	}
	var data, sum []byte
	if err := s.DB.QueryRowContext(ctx, "SELECT record,checksum FROM constella_ledger_undo WHERE tip=$1", child.ID[:]).Scan(&data, &sum); err != nil {
		t.Fatal(err)
	}
	var undo recoveryUndo
	if err := decodeRecovery(data, sum, &undo); err != nil || undo.Previous != *c {
		t.Fatal("lost checkpoint in undo", err)
	}
	replaceUndo := func(body, digest []byte) {
		t.Helper()
		if _, err := s.DB.ExecContext(ctx, "UPDATE constella_ledger_undo SET record=$1,checksum=$2 WHERE tip=$3", body, digest, child.ID[:]); err != nil {
			t.Fatal(err)
		}
	}
	undo.Meta["sci_claims"] = "18446744073709551616"
	bad, digest, err := encodeRecovery(undo)
	if err != nil {
		t.Fatal(err)
	}
	replaceUndo(bad, digest[:])
	if _, _, err := s.RollbackRecovery(ctx, child.ID); err == nil {
		t.Fatal("out-of-range undo metadata accepted")
	}
	replaceUndo(data, sum)
	if id, height, err := s.RollbackRecovery(ctx, child.ID); err != nil || id != parent.ID || height != parent.Height {
		t.Fatalf("rollback: %v", err)
	}
	tx, err = s.DB.BeginTx(ctx, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	if restored, err := readCheckpoint(ctx, tx); err != nil || *restored != *c {
		t.Fatal("checkpoint did not survive undo", err)
	}
	if restored, err := readMeta(ctx, tx); err != nil || restored["sci_claims"] != meta["sci_claims"] {
		t.Fatal("science counter did not survive undo", err)
	}
}
