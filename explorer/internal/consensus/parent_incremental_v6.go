//go:build statev6 || protocolv7

package consensus

import (
	"bytes"
	"errors"

	"github.com/craigderington/constella/explorer/internal/proto"
	"github.com/craigderington/constella/explorer/internal/statetree"
)

// One state for the preferred tip. Account records and their tree grow with
// current accounts, not with paid claims, transaction history or fork count.
type parentCache = *branchCheckpoint

type branchCheckpoint struct {
	acc   *Accumulator
	nodes checkpointMap
	ref   statetree.Ref
	value proto.Hash
}

// A speculative tree update writes only changed paths. A nil value is a
// deletion. A failed history write discards this overlay without an undo.
type checkpointPatch struct {
	base checkpointMap
	checkpointMap
}

func (p checkpointPatch) Get(k statetree.Location) ([]byte, error) {
	if _, ok := p.checkpointMap[k]; ok {
		return p.checkpointMap.Get(k)
	}
	return p.base.Get(k)
}

func (p checkpointPatch) Delete(k statetree.Location) error {
	p.checkpointMap[k] = nil
	return nil
}

func contextStart(height uint32) uint32 {
	const window = max(proto.PPLNSN, proto.SciWindow)
	if height <= window {
		return 1
	}
	return SciEpoch(height-window+1) + 1
}

func checkpointValue(tip *Node, accounts int, ref statetree.Ref) (proto.Hash, error) {
	root, err := ref.Root()
	if err != nil {
		return proto.Hash{}, err
	}
	g := proto.Genesis()
	records := uint64(accounts) + 1 + (uint64(tip.Height) + 1 - uint64(contextStart(tip.Height)))
	return (statetree.Checkpoint{Network: proto.ChainID(), Genesis: g.ID(), Tip: tip.ID,
		Height: uint64(tip.Height), Accounts: uint64(accounts), Records: records, MapRoot: root}).Value(), nil
}

func genesisCheckpoint() (*branchCheckpoint, error) {
	g := proto.Genesis()
	n := &Node{Msg: &proto.Msg{Share: g}, ID: g.ID()}
	acc, err := NewAccumulator(n, &Ledger{Accounts: map[proto.Hash]*Account{}})
	if err != nil {
		return nil, err
	}
	nodes := checkpointMap{}
	tree := statetree.Tree{Store: nodes, Ref: statetree.Empty()}
	key, _ := statetree.RecordKey(statetree.TotalsRecord, proto.Hash{})
	if err := tree.Set(key, (statetree.Totals{}).Value()); err != nil {
		return nil, err
	}
	value, err := checkpointValue(n, 0, tree.Ref)
	if err != nil {
		return nil, err
	}
	return &branchCheckpoint{acc, nodes, tree.Ref, value}, nil
}

// stage is only for individually validated nodes. Copy the reward context
// into private, detached records so it cannot retain an ancestry chain or
// alias the public nodes returned to the indexer.
func (s *branchCheckpoint) stage(n *Node) (func() error, error) {
	tip := s.acc.Tip()
	if n == nil || n.Msg == nil || n.Height == 0 || n.Height != tip.Height+1 ||
		n.Msg.Share.Height != n.Height || n.Msg.Share.Prev != tip.ID || n.Msg.Share.ID() != n.ID ||
		n.Msg.Share.ParentState != s.value || proto.ShareRoot(n.Msg.Txs, n.Msg.Claims) != n.Msg.Share.TxRoot {
		return nil, errors.New("inconsistent checkpoint continuation")
	}
	msg, err := prepareV6(n.Msg, 0)
	if err != nil {
		return nil, errors.New("invalid checkpoint continuation encoding")
	}
	next := &Node{ID: n.ID, Height: n.Height, TLen: n.TLen, Msg: msg, Parent: tip}
	update, err := s.acc.Prepare(next)
	next.Parent = nil
	if err != nil {
		return nil, err
	}

	patch := checkpointPatch{s.nodes, checkpointMap{}}
	tree := statetree.Tree{Store: patch, Ref: s.ref}
	accounts := s.acc.Ledger().Accounts
	count := len(accounts)
	d := update.Delta
	for addr, a := range d.Accounts {
		if accounts[addr] == nil {
			count++
		}
		key, _ := statetree.RecordKey(statetree.AccountRecord, addr)
		value := statetree.AccountValue(addr, a.Balance, a.Nonce, uint64(a.Shares))
		if err := tree.Set(key, value); err != nil {
			return nil, err
		}
	}
	totals := statetree.Totals{Escrow: d.Escrow, Txs: d.Txs, SciPaid: d.SciPaid,
		Blocks: uint64(d.Blocks), SciClaims: d.SciClaims}
	key, _ := statetree.RecordKey(statetree.TotalsRecord, proto.Hash{})
	if err := tree.Set(key, totals.Value()); err != nil {
		return nil, err
	}
	// The window drops an entire epoch when its oldest payout crosses
	// that boundary. Unchanged leaves need no ancestry reads or updates.
	for h := contextStart(tip.Height); h < contextStart(next.Height); h++ {
		if err := tree.Delete(statetree.ContextKey(uint64(h))); err != nil {
			return nil, err
		}
	}
	raw, err := statetree.ContextValue(uint64(next.Height), next.ID, msg.Raw)
	if err != nil {
		return nil, err
	}
	if err := tree.Set(statetree.ContextKey(uint64(next.Height)), raw); err != nil {
		return nil, err
	}
	value, err := checkpointValue(next, count, tree.Ref)
	if err != nil {
		return nil, err
	}
	return func() error {
		if err := s.acc.Commit(update); err != nil {
			return err
		}
		for k, v := range patch.checkpointMap {
			if v == nil {
				delete(s.nodes, k)
			} else {
				s.nodes[k] = v
			}
		}
		s.ref, s.value = tree.Ref, value
		return nil
	}, nil
}

// A restarted disk chain already has a verified, indexed canonical order.
// Stream it directly without displacing the shared lookup cache. A short or
// divergent batch is a storage error, not an invalid incoming proof.
func (s *branchCheckpoint) replayCanonical(history History, end *Node) error {
	for s.acc.Tip().Height < end.Height {
		height := s.acc.Tip().Height
		limit := int(min(end.Height-height, LedgerBatch))
		batch, err := history.Canonical(height+1, limit)
		if err != nil {
			return err
		}
		if len(batch) != limit {
			return errors.New("incomplete canonical checkpoint history")
		}
		if err := s.replayBatch(batch); err != nil {
			return err
		}
	}
	if s.acc.Tip().ID != end.ID {
		return errors.New("canonical checkpoint history has another tip")
	}
	return nil
}

// For an arbitrary fork, walk that exact branch in forward order. Splitting
// ranges trades additional ancestor reads for bounded scratch memory: at most
// one batch of nodes and 32 split points, even on a deep fork.
func (s *branchCheckpoint) replay(end *Node, count uint32) error {
	ancestor := func(n *Node) (*Node, error) {
		if n == nil || n.Msg == nil || n.Height == 0 {
			return nil, errors.New("missing checkpoint ancestor")
		}
		p, err := n.ParentNode()
		if err != nil {
			return nil, err
		}
		if p == nil || p.Height+1 != n.Height || n.Msg.Share.Prev != p.ID {
			return nil, errors.New("broken checkpoint ancestry")
		}
		return p, nil
	}
	if count > LedgerBatch {
		right := count / 2
		mid := end
		for range right {
			var err error
			mid, err = ancestor(mid)
			if err != nil {
				return err
			}
		}
		if err := s.replay(mid, count-right); err != nil {
			return err
		}
		return s.replay(end, right)
	}
	var batch [LedgerBatch]*Node
	for i := count; i > 0; i-- {
		batch[i-1] = end
		var err error
		end, err = ancestor(end)
		if err != nil {
			return err
		}
	}
	if end.ID != s.acc.Tip().ID || end.Height != s.acc.Tip().Height || end.Msg == nil || end.Msg.Share != s.acc.Tip().Msg.Share {
		return errors.New("checkpoint ancestry does not match replay base")
	}
	return s.replayBatch(batch[:count])
}

func (s *branchCheckpoint) replayBatch(batch []*Node) error {
	for _, n := range batch {
		commit, err := s.stage(n)
		if err != nil {
			return err
		}
		if err := commit(); err != nil {
			return err
		}
	}
	return nil
}

func (c *Chain) planV6(n *Node, preferred bool) (func(), error) {
	parent := n.Parent
	if parent == nil || parent.Msg == nil || parent.ID != n.Msg.Share.Prev ||
		parent.Msg.Share.ID() != parent.ID || parent.Msg.Share.Height != parent.Height {
		return nil, errors.New("inconsistent checkpoint parent")
	}
	s := c.parentState
	if s == nil || s.acc.Tip().ID != parent.ID {
		var err error
		s, err = genesisCheckpoint()
		if err != nil {
			return nil, err
		}
		if c.history != nil && parent.ID == c.Tip.ID {
			err = s.replayCanonical(c.history, parent)
		} else {
			err = s.replay(parent, parent.Height)
		}
		if err != nil {
			return nil, err
		}
	}
	if parent.Height > 0 {
		// The checkpoint must correspond to the owned, accepted
		// payload, not just the caller's copy of the same header ID.
		if _, err := prepareV6(parent.Msg, 0); err != nil ||
			!bytes.Equal(parent.Msg.Raw, s.acc.Tip().Msg.Raw) || parent.TLen != s.acc.Tip().TLen {
			return nil, errors.New("checkpoint parent payload changed")
		}
	}
	if n.Msg.Share.ParentState != s.value {
		return nil, ErrInvalid
	}
	if !preferred {
		return nil, nil
	}
	commit, err := s.stage(n)
	if err != nil {
		return nil, err
	}
	return func() {
		// Chain is single-writer. A stale update cannot normally occur.
		// Discard the entire cache on failure and rebuild from verified history.
		if err := commit(); err != nil {
			c.parentState = nil
			return
		}
		c.parentState = s
	}, nil
}
