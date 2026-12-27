package consensus

import (
	"fmt"
	"math"
	"reflect"
	"testing"

	"github.com/craigderington/constella/explorer/internal/proto"
)

// Exercise a real full payout window in the recovery and transaction-backed
// accumulators. Seed only the cumulative count to avoid replaying millions of
// blocks. A failed speculative payout must leave the committed state intact.
func TestScienceClaimCounterBoundaries(t *testing.T) {
	path := accountingPath(proto.SciWindow, proto.MaxSci)
	for _, n := range path[1:] {
		for i := range n.Msg.Claims {
			n.Msg.Claims[i].K = uint64(n.Height)*proto.MaxSci + uint64(i)
		}
	}
	last := path[len(path)-1]
	last.TLen = proto.BlockK
	full, prior := Build(path), Build(path[:len(path)-1])
	const batch = proto.SciWindow * proto.MaxSci
	if full.SciClaims-prior.SciClaims != batch {
		t.Fatalf("fixture missed full payable window of %d claims", batch)
	}
	maximum := uint64(math.MaxUint32)
	if proto.ShareVersion == 6 {
		maximum = math.MaxUint64
	}
	if uint64(^ScienceClaimCount(0)) != maximum {
		t.Fatal("incorrect science counter width for this protocol")
	}
	for _, start := range []uint64{math.MaxUint32 - batch + 1, maximum - batch, maximum - batch + 1, maximum} {
		for _, owned := range []bool{false, true} {
			t.Run(fmt.Sprintf("start-%d/owned-%t", start, owned), func(t *testing.T) {
				base := ledgerTotals(prior, nil)
				base.SciClaims = ScienceClaimCount(start)
				var a *Accumulator
				var err error
				if owned {
					a, err = ResumeOwnedAccumulator(last.Parent, base)
				} else {
					base.Accounts = Build(path[:len(path)-1]).Accounts
					a, err = ResumeAccumulator(last.Parent, base)
				}
				if err != nil {
					t.Fatal(err)
				}
				prepare := func() (*LedgerUpdate, error) {
					if !owned {
						return a.Prepare(last)
					}
					return a.PrepareOwned(last, func(addr proto.Hash) (Account, bool, error) {
						if v := prior.Accounts[addr]; v != nil {
							return *v, true, nil
						}
						return Account{}, false, nil
					})
				}
				if maximum-start < batch {
					defer func() {
						if got := recover(); got != "ledger science claim count overflow" {
							t.Fatalf("expected claim overflow, got %v", got)
						}
						if a.Tip() != last.Parent || uint64(a.Ledger().SciClaims) != start ||
							(!owned && !reflect.DeepEqual(a.Ledger().Accounts, prior.Accounts)) {
							t.Fatal("overflow changed the committed ledger")
						}
					}()
					_, _ = prepare()
					t.Fatal("overflow accepted")
				}
				u, err := prepare()
				if err != nil {
					t.Fatal(err)
				}
				if uint64(a.Ledger().SciClaims) != start || uint64(u.Delta.SciClaims) != start+batch ||
					u.Delta.SciPaid != full.SciPaid || u.Delta.Escrow != full.Escrow {
					t.Fatal("wrong speculative totals")
				}
				if err := a.Commit(u); err != nil || uint64(a.Ledger().SciClaims) != start+batch {
					t.Fatalf("failed to commit full science count: %v", err)
				}
			})
		}
	}
}
