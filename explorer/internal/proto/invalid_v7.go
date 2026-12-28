//go:build (fixturev7 && !protocolv7) || (protocolv7 && (statev6 || protocolv4 || protocolv5 || mainnet || recoverytestnet))

package proto

// Reject ambiguous build tags even if a legacy profile would otherwise compile.
// The only supported January tag sets are protocolv7 and protocolv7,fixturev7.
var _ = invalidNetworkTags_use_protocolv7_alone_or_with_fixturev7
