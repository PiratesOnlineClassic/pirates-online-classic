# Opt-in pirate revival

The July 30, 2009 release notes say a revive consumes one smallest-available
tonic and avoids jail. The community guide describes a close-range interaction
that can be interrupted. Neither source specifies its duration, exact range,
which situations allow revival, what interruption means, or how much health the
tonic restores. The values below are explicit compatibility choices, not claims
about Disney's implementation.

## Compatibility behavior

`want-revive-system` defaults to `#f`; that preserves the existing death and
jail flow. When enabled:

- The server opens a six-second revive window for a defeated player on foot in
  an ordinary game area. The existing two-second death animation remains, and
  the client delays its normal jail request until the window closes. Ships,
  jail, PVP, treasure maps, and privateering keep their existing timing and
  defeat flow.
- A living same-team pirate can start a three-second interaction within six
  game units. The server rechecks range, area, team, health, combat state and
  inventory throughout the interaction.
- The client prompt is intentionally permissive about the helper's current
  state, team, and area; the server remains authoritative and rejects an
  ineligible helper. This avoids hiding a valid prompt when the local helper's
  state changes without a target update.
- Escape, leaving range or the area, entering combat, death, or either player's
  disconnect interrupts the interaction. An interrupted or invalid attempt
  consumes nothing. The server chooses the lowest-ID available tonic and
  consumes one only when the revive completes.
- For the otherwise undocumented health result, revival restores HP equal to
  that tonic's ordinary HP value, capped by the defeated pirate's adjusted
  maximum. It does not restore Mojo or Power. A successful revive avoids jail
  and the jail flow's Vitae penalty.
- The window is not offered aboard ships, in PVP, in treasure maps, or during
  privateering. Those existing specialized defeat flows remain unchanged.
- While the window is open, a client cannot request a game-state exit from
  `Death`; only a completed server-validated revive or normal window expiry can
  leave that state. Early `avatarDied` messages from older clients are deferred.
  If the window expires and jail setup fails, the deferred fallback releases
  the avatar as the existing non-window fallback does.

These policies favor server-authoritative, interruptible behavior without
guessing a full-health revive. Revisit the compatibility choices if stronger
historical evidence becomes available.

## Protocol and rollout

This implementation reuses the existing `DistributedReputationAvatar`
interaction messages (`requestInteraction`, `requestExit`, `acceptInteraction`,
and `setUserId`); it adds no Distributed Class fields and requires no generated
schema or database migration. The server owns validation, timing, tonic
selection/consumption, and the final health/state update. The client only
exposes the prompt and delays the normal jail request.

Deploy the same application revision to all AI districts and clients before
enabling the feature. Older clients do not have the revive prompt or the
successful-revive death-track cancellation and are unsupported as revive
targets; a server-only rollout is not sufficient. Set `want-revive-system #t` in the private
`config/personal.prc` loaded by both client and AI, then restart them. Leave the
setting off during a staged rollout: mismatched settings can hide the prompt,
make the client wait unnecessarily, or disrupt the death flow after a revive.

To roll back, set `want-revive-system #f` on clients and AI and restart them.
No protocol migration or persistent data cleanup is required.

## Focused validation

Run the pirate AI tests, including `tests/pirates/pirate/test_player_pirate_ai.py`,
and the interaction tests after enabling the opt-in setting in the test
configuration. Verify that disabled mode retains the existing jail behavior,
and that no tonic is consumed on interruption, invalid state/range, or a
missing inventory.
