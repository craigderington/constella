//go:build protocolv7 && fixturev7 && !statev6 && !protocolv4 && !protocolv5 && !mainnet && !recoverytestnet

package proto

// Disposable proof corpus only. No release profile accepts its history.
const (
	GenesisTime      = 1767225600
	ShareVersion     = 7
	BlockK           = 6
	Magic            = 0x51375443
	NetworkMarker    = 10
	NetworkHeader    = "network_fixture_v7.h"
	parentStateBytes = 32
)
