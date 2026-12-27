//go:build statev6 && !protocolv4 && !protocolv5 && !mainnet && !recoverytestnet

package proto

// Offline protocol experiment. This identity must never be used for launch.
const (
	GenesisTime      = 1798761600
	ShareVersion     = 6
	BlockK           = 6
	Magic            = 0x4d365443
	NetworkMarker    = 8
	NetworkHeader    = "network_state_v6.h"
	parentStateBytes = 32
)

type parentField struct{ ParentState Hash }

func (s *Share) writeParent(b []byte) { copy(b, s.ParentState[:]) }
func (s *Share) readParent(b []byte)  { copy(s.ParentState[:], b) }
