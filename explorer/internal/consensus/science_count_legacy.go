//go:build !statev6 && !protocolv7

package consensus

// ScienceClaimCount retains the legacy arithmetic and the JSON decoder's
// uint32 range checks for checkpoints, snapshots and nested undo records.
type ScienceClaimCount = uint32

const ScienceClaimBits = 32
