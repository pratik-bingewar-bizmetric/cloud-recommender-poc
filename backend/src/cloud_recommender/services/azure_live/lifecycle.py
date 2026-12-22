"""Azure subscription lifecycle handling (U6.3).

Authentication success is not subscription availability. Independent CLI verification (2026-12-04) showed
the signed-in identity authenticated successfully while "Azure subscription 1" is Disabled. A Disabled
(or Warned/Deleted/Expired/PastDue) subscription must never be treated as healthy or active, must not be
used for live discovery or financial synchronization, but its historical evidence stays inspectable and
the connection is never deleted automatically.
"""

from __future__ import annotations

from dataclasses import dataclass

# ARM subscription states (Microsoft.Resources subscriptions API): Enabled, Warned, PastDue, Disabled, Deleted.
_ACTIVE = {"enabled"}
_LIMITED = {"warned", "pastdue"}


@dataclass(frozen=True)
class SubscriptionLifecycle:
    state: str | None
    label: str
    is_active: bool
    supports_live_discovery: bool
    supports_financial_sync: bool
    historical_evidence_available: bool
    reason: str


def classify_subscription_state(state: str | None) -> SubscriptionLifecycle:
    """Pure classification of an ARM subscription state. Unknown or missing state is not assumed Enabled."""
    if state is None or not state.strip():
        return SubscriptionLifecycle(
            None,
            "Unknown",
            False,
            False,
            False,
            True,
            "Subscription state was not reported; live operations are not assumed to be supported.",
        )
    key = state.strip().lower()
    label = state.strip()
    if key in _ACTIVE:
        return SubscriptionLifecycle(
            label, "Enabled", True, True, True, True, "Subscription is enabled."
        )
    if key in _LIMITED:
        return SubscriptionLifecycle(
            label,
            label,
            False,
            True,
            False,
            True,
            f"Subscription is {label}: read access may work but financial synchronization is not supported.",
        )
    return SubscriptionLifecycle(
        label,
        label,
        False,
        False,
        False,
        True,
        f"Subscription is {label}: live discovery and financial synchronization are not supported. "
        "Historical billing and inventory evidence remain available where authorized.",
    )
