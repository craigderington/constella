//go:build !statev6 && !protocolv7

package consensus

import "github.com/craigderington/constella/explorer/internal/proto"

// Compiled out on profiles whose proof header has no parent-state field.
type parentCache struct{}

func prepareV6(m *proto.Msg, _ int64) (*proto.Msg, error) { return m, nil }
func (*Chain) planV6(*Node, bool) (func(), error)         { return nil, nil }
