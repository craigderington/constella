package web

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/craigderington/constella/explorer/internal/proto"
	"github.com/craigderington/constella/explorer/internal/store"
	"github.com/lib/pq"
)

func isolatedStore(t *testing.T) *store.Store {
	t.Helper()
	dsn := os.Getenv("EXPLORER_TEST_DB")
	if dsn == "" {
		t.Skip("disposable SQL fixture not selected")
	}
	admin, err := sql.Open("postgres", dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { admin.Close() })
	name := fmt.Sprintf("constella_web_cold_%x", time.Now().UnixNano())
	if _, err := admin.ExecContext(t.Context(), `CREATE SCHEMA `+pq.QuoteIdentifier(name)); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		admin.ExecContext(context.Background(), `DROP SCHEMA `+pq.QuoteIdentifier(name)+` CASCADE`)
	})
	var privateDSN string
	if strings.Contains(dsn, "://") {
		privateDSN = dsn + "&search_path=" + name
	} else {
		privateDSN = dsn + " search_path=" + name
	}
	st, err := store.Open(t.Context(), privateDSN)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { st.DB.Close() })
	return st
}

func TestStatsAndBlocksIdentifyCompiledChainAtEmptyGenesis(t *testing.T) {
	routes := New(isolatedStore(t)).Routes()
	genesis := proto.Genesis()
	for _, path := range []string{"/api/stats", "/api/blocks"} {
		w := httptest.NewRecorder()
		routes.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
		if w.Code != 200 || !json.Valid(w.Body.Bytes()) ||
			w.Header().Get("X-Constella-Chain-ID") != proto.ChainIDHex() ||
			w.Header().Get("X-Constella-Genesis") != fmt.Sprintf("%x", genesis.ID()) {
			t.Fatalf("%s: %d %v %s", path, w.Code, w.Header(), w.Body.String())
		}
		if path == "/api/blocks" && strings.TrimSpace(w.Body.String()) != "[]" {
			t.Fatalf("unexpected blocks: %s", w.Body.String())
		}
	}
}

func TestPartialRefreshCannotMixNetworks(t *testing.T) {
	routes := New(isolatedStore(t)).Routes()
	for _, partial := range []string{"1", "2"} {
		for _, chain := range []string{proto.ChainIDHex(), "foreign", ""} {
			r := httptest.NewRequest("GET", "/", nil)
			r.Header.Set("X-Partial", partial)
			r.Header.Set("X-Constella-Chain-ID", chain)
			w := httptest.NewRecorder()
			routes.ServeHTTP(w, r)
			want := 200
			if chain == "foreign" || (chain == "" && proto.NetworkName() == "mainnet") {
				want = 409
			}
			if w.Code != want || w.Header().Get("X-Constella-Chain-ID") != proto.ChainIDHex() {
				t.Fatalf("partial=%s chain=%q: %d %v", partial, chain, w.Code, w.Header())
			}
		}
	}
}

func TestArchivedCoverageKeepsCurrentBalanceAndNeverReportsMissing(t *testing.T) {
	st := isolatedStore(t)
	if _, err := st.DB.ExecContext(t.Context(), `CREATE TABLE constella_history_layout(id BOOLEAN); CREATE TABLE constella_history_ranges(low BIGINT,high BIGINT,state TEXT,manifest TEXT,copy_a TEXT,copy_b TEXT); INSERT INTO constella_history_ranges VALUES(0,128,'cold','pinned-manifest','/private/copy-a','/private/copy-b')`); err != nil {
		t.Fatal(err)
	}
	addr := strings.Repeat("01", 32)
	if _, err := st.DB.ExecContext(t.Context(), `INSERT INTO accounts(addr,balance,nonce,shares,blocks,earned) VALUES(decode($1,'hex'),123,7,3,1,99)`, addr); err != nil {
		t.Fatal(err)
	}
	routes := New(st).Routes()
	request := func(path string) *httptest.ResponseRecorder {
		t.Helper()
		w := httptest.NewRecorder()
		routes.ServeHTTP(w, httptest.NewRequest("GET", path, nil))
		return w
	}
	w := request("/api/address/" + addr)
	var account map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &account); err != nil || w.Code != 200 {
		t.Fatal(w.Code, w.Body.String(), err)
	}
	if account["balance"] != float64(123) || account["nonce"] != float64(7) || account["txs"] != nil || account["payouts"] != nil || account["historical_coverage"] == nil {
		t.Fatal(account)
	}
	for _, path := range []string{"/api/share/" + addr, "/share/" + addr, "/height/1"} {
		w := request(path)
		if w.Code != 503 {
			t.Fatal("archived data appeared missing", path, w.Code, w.Body.String())
		}
	}
	w = request("/api/coverage")
	if w.Code != 200 || strings.Contains(w.Body.String(), "/private/") || !strings.Contains(w.Body.String(), `"missing_history_is_zero":false`) {
		t.Fatal(w.Code, w.Body.String())
	}
}
