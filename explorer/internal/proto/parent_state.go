//go:build statev6 || protocolv7

package proto

type parentField struct{ ParentState Hash }

func (s *Share) writeParent(b []byte) { copy(b, s.ParentState[:]) }
func (s *Share) readParent(b []byte)  { copy(s.ParentState[:], b) }
