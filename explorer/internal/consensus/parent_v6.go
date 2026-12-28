//go:build statev6 || protocolv7

package consensus

import (
	"bytes"
	"errors"
	"slices"

	"github.com/craigderington/constella/explorer/internal/proto"
	"github.com/craigderington/constella/explorer/internal/statetree"
)

// Only the local historical replay path uses a zero clock. Live submissions
// must wait until genesis, including shares whose parent has yet to arrive.
func prepareV6(m *proto.Msg, now int64) (*proto.Msg, error) {
	if m == nil || m.Share.Height == 0 || m.Share.ParentState == (proto.Hash{}) ||
		m.Share.Time < proto.GenesisTime || now != 0 && now < proto.GenesisTime {
		return nil, ErrInvalid
	}
	// Freeze owned, canonical bytes before keeping either a node or an orphan.
	// The next checkpoint covers the raw continuation records.
	decoded, err := proto.ParseMsg(m.Raw)
	if err != nil || decoded.Share != m.Share || !slices.Equal(decoded.Txs, m.Txs) || !slices.Equal(decoded.Claims, m.Claims) {
		return nil, ErrInvalid
	}
	return decoded, nil
}

type checkpointMap map[statetree.Location][]byte

func (m checkpointMap) Get(k statetree.Location) ([]byte, error) { return bytes.Clone(m[k]), nil }
func (m checkpointMap) Put(k statetree.Location, b []byte) error { m[k] = bytes.Clone(b); return nil }
func (m checkpointMap) Delete(k statetree.Location) error        { delete(m, k); return nil }

// ParentCheckpoint is an offline reference implementation. Replay the
// already validated branch identified by the incoming share, never c.Tip.
func ParentCheckpoint(parent *Node) (proto.Hash, error) {
	var zero proto.Hash
	if parent == nil {
		return zero, errors.New("missing parent")
	}
	path := []*Node{}
	for n := parent; n != nil; {
		if n.Msg == nil || n.Msg.Share.Height != n.Height || n.Msg.Share.ID() != n.ID {
			return zero, errors.New("inconsistent parent header")
		}
		path = append(path, n)
		prev, err := n.ParentNode()
		if err != nil {
			return zero, err
		}
		if n.Height > 0 && (prev == nil || prev.Height != n.Height-1 || prev.ID != n.Msg.Share.Prev) {
			return zero, errors.New("broken parent branch")
		}
		n = prev
	}
	slices.Reverse(path)
	genesis := proto.Genesis()
	if path[0].Msg.Share != genesis {
		return zero, errors.New("foreign genesis")
	}
	l := Build(path)
	tree := statetree.Tree{Store: checkpointMap{}, Ref: statetree.Empty()}
	totals := statetree.Totals{Escrow: l.Escrow, Txs: l.Txs, SciPaid: l.SciPaid, Blocks: uint64(l.Blocks), SciClaims: l.SciClaims}
	key, _ := statetree.RecordKey(statetree.TotalsRecord, zero)
	if err := tree.Set(key, totals.Value()); err != nil {
		return zero, err
	}
	for addr, account := range l.Accounts {
		key, _ := statetree.RecordKey(statetree.AccountRecord, addr)
		value := statetree.AccountValue(addr, account.Balance, account.Nonce, uint64(account.Shares))
		if err := tree.Set(key, value); err != nil {
			return zero, err
		}
	}
	lo := max(1, len(path)-max(proto.PPLNSN, proto.SciWindow))
	start := int(SciEpoch(uint32(lo))) + 1
	for _, n := range path[start:] {
		h := uint64(n.Height)
		msg, err := prepareV6(n.Msg, 0)
		if err != nil {
			return zero, errors.New("inconsistent parent payload")
		}
		val, err := statetree.ContextValue(h, n.ID, msg.Raw)
		if err != nil {
			return zero, err
		}
		if err := tree.Set(statetree.ContextKey(h), val); err != nil {
			return zero, err
		}
	}
	root, err := tree.Ref.Root()
	if err != nil {
		return zero, err
	}
	cp := statetree.Checkpoint{Network: proto.ChainID(), Genesis: genesis.ID(), Tip: parent.ID,
		Height: uint64(parent.Height), Accounts: uint64(len(l.Accounts)),
		Records: uint64(len(l.Accounts)) + 1 + uint64(len(path)-start), MapRoot: root}
	return cp.Value(), nil
}
