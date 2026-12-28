//go:build protocolv7 && !fixturev7 && !statev6 && !protocolv4 && !protocolv5 && !mainnet && !recoverytestnet

package proto

// Dedicated January review profile. Never share state with the v6 development chain.
const (
	GenesisTime      = 1798761600
	ShareVersion     = 7
	BlockK           = 6
	Magic            = 0x4d375443
	NetworkMarker    = 9
	NetworkHeader    = "network_mainnet_v7.h"
	parentStateBytes = 32
)
