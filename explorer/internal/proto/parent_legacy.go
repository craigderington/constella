//go:build !statev6 && !protocolv7

package proto

const parentStateBytes = 0

type parentField struct{}

func (*Share) writeParent([]byte) {}
func (*Share) readParent([]byte)  {}
