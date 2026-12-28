//go:build statev6 || protocolv7

package consensus

// ScienceClaimCount counts payable entries across reward windows. One claim
// can contribute to many blocks, so the count is not bounded by share height.
type ScienceClaimCount = uint64

const ScienceClaimBits = 64
