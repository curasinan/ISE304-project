"""Errors the gateway raises. Each has a stable ``code`` for the HTTP error envelope."""

from decimal import Decimal

from tacticlens_ai.usage.base import QuotaScope


def format_usd(micro_usd: int) -> str:
    """Micro-USD as US dollars with two to six decimal places: 5.00, 0.000701."""
    whole, _, fraction = f"{Decimal(micro_usd) / 1_000_000:.6f}".partition(".")
    return f"{whole}.{fraction.rstrip('0').ljust(2, '0')}"


class GatewayError(Exception):
    code = "gateway_error"


class UnknownModel(GatewayError, ValueError):
    code = "invalid_request"

    def __init__(self, alias: str, known: list[str]) -> None:
        super().__init__(
            f"Unknown model {alias!r}. A request names a model by its configured alias: "
            f"{', '.join(sorted(known))}."
        )
        self.alias = alias


class InputTooLarge(GatewayError):
    code = "input_too_large"

    def __init__(self, *, limit_chars: int, actual_chars: int) -> None:
        super().__init__(
            f"The input is too long: {actual_chars} characters, and the limit is {limit_chars}."
        )
        self.limit_chars = limit_chars
        self.actual_chars = actual_chars


class QuotaExceeded(GatewayError):
    """The monthly cost limit does not cover another request (FR-37, UC-11 E1)."""

    code = "quota_exceeded"

    def __init__(
        self,
        *,
        team_id: str,
        scope: QuotaScope,
        month: str,
        limit_micro_usd: int,
        remaining_micro_usd: int,
    ) -> None:
        left = (
            f"{format_usd(remaining_micro_usd)} of {format_usd(limit_micro_usd)} US dollars are "
            f"left for {month} (UTC), and that does not cover another request"
        )
        if scope == "team":
            message = (
                f"The monthly AI cost quota of team {team_id} is used up: {left}. "
                "An administrator can change the quota."
            )
        else:
            message = (
                f"The monthly AI budget of the whole system is used up: {left}. "
                "An administrator can change the budget."
            )
        super().__init__(message)
        self.team_id = team_id
        self.scope: QuotaScope = scope
        self.month = month
        self.limit_micro_usd = limit_micro_usd
        self.remaining_micro_usd = remaining_micro_usd


class ProviderRejected(GatewayError):
    """The provider rejected the request itself; sending it again would not help."""

    code = "provider_rejected"

    def __init__(self, model: str) -> None:
        super().__init__("The language model service rejected the request.")
        self.model = model


class AllModelsFailed(GatewayError):
    """No model produced an answer. There is no answer to show (NFR-11)."""

    code = "all_models_failed"

    def __init__(self, failures: tuple[tuple[str, str], ...]) -> None:
        # Which model failed and how is in ``failures`` and in the log, not in the message:
        # the message may be shown to a user.
        super().__init__("No language model could answer the request. Please try again later.")
        self.failures = failures
