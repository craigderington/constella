//go:build protocolv7 && fixturev7

package main

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"slices"
	"testing"
	"time"

	"github.com/craigderington/constella/explorer/internal/proto"
)

// This test is run by tests/review_relay.sh only, on an internal loopback
// network with an empty, disposable database. Never use an inherited DSN.
func TestIsolatedRelay(t *testing.T) {
	if os.Getenv("CONSTELLA_FIXTURE_TEST") != "isolated-pg16" {
		t.Skip("run bash tests/review_relay.sh")
	}
	if proto.ChainIDHex() != "fc1d8c0f5e9350d7" {
		t.Fatal("refusing non-fixture identity")
	}
	t.Setenv("EXPLORER_NODE", "127.0.0.1:17047")
	t.Setenv("EXPLORER_HTTP", "127.0.0.1:13071")
	t.Setenv("EXPLORER_DB", "host=/tmp/qa/socket user=postgres dbname=fixture sslmode=disable")
	t.Setenv("EXPLORER_OBSERVATORY", "1")
	history, err := os.ReadFile("/qa/history")
	if err != nil {
		t.Fatal(err)
	}
	// Independently replay the canonical prefix. Several shares can pay the same account.
	const frame = proto.ShareSize + 6
	if len(history) != 29*frame {
		t.Fatal("incomplete history")
	}
	miners := make(map[proto.Hash]bool)
	genesis := proto.Genesis()
	tip := genesis.ID()
	for i := range 28 {
		offset := i*frame + 2
		msg, err := proto.ParseMsg(history[offset : offset+proto.ShareSize+4])
		if err != nil || msg.Share.Prev != tip || msg.Share.Height != uint32(i+1) || len(msg.Txs) != 0 {
			t.Fatalf("bad canonical record %d", i)
		}
		miners[msg.Share.Miner] = true
		tip = msg.Share.ID()
	}
	expected := hex.EncodeToString(tip[:])
	coverage := fmt.Sprint(len(miners))
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	start := time.Now()
	done := make(chan error, 1)
	go func() { done <- run(ctx) }()
	client := &http.Client{Timeout: 2 * time.Second}
	var last string
	poll := func() bool {
		resp, err := client.Get("http://127.0.0.1:13071/api/stats")
		if err != nil {
			last = err.Error()
			return false
		}
		defer resp.Body.Close()
		var result struct {
			Meta map[string]string `json:"meta"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
			last = err.Error()
			return false
		}
		m := result.Meta
		last = fmt.Sprintf("code=%d chain=%s tip=%s height=%s peer=%s check=%s coverage=%s/%s", resp.StatusCode, m["chain_id"], m["tip"], m["height"], m["peer"], m["check"], m["check_count"], m["check_total"])
		// A restart can expose the preceding process's successful check.
		// Require a new node reply, even when the recovered tip is correct.
		checked, err := time.Parse(time.RFC3339, m["check_at"])
		if err != nil || !checked.After(start) {
			return false
		}
		return resp.StatusCode == 200 && m["chain_id"] == proto.ChainIDHex() && m["tip"] == expected && m["height"] == "28" && m["peer"] == "true" && m["check"] == "ok" && m["check_height"] == "28" && m["check_count"] == coverage && m["check_total"] == coverage
	}
	for !poll() {
		if time.Since(start) > 60*time.Second {
			t.Fatalf("timeout: %s", last)
		}
		select {
		case err := <-done:
			t.Fatalf("startup: %v", err)
		case <-time.After(250 * time.Millisecond):
		}
	}
	ready := time.Since(start)
	var samples []time.Duration
	for range 100 {
		at := time.Now()
		if !poll() {
			t.Fatalf("lost agreement during sample: %s", last)
		}
		samples = append(samples, time.Since(at))
	}
	slices.Sort(samples)
	t.Logf("%s ready=%s p95=%s p99=%s", last, ready, samples[94], samples[98])
	if ready > 60*time.Second || samples[98] > 2*time.Second {
		t.Fatal("fixture exceeded budget")
	}
	cancel()
	if err := <-done; err != nil && !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}
