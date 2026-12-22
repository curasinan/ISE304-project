"""Errors of the assistant. Each has a stable ``code`` and an HTTP status."""


class AssistantError(Exception):
    code = "assistant_error"
    status = 500


class Forbidden(AssistantError):
    """The user may not ask this question (FR-04, NFR-02, UC-06 E2)."""

    code = "forbidden"
    status = 403


class NotAMember(Forbidden):
    def __init__(self) -> None:
        super().__init__("You are not a member of this team.")


class RoleNotAllowed(Forbidden):
    def __init__(self) -> None:
        super().__init__("Your role in this team may not use the assistant.")


class MatchNotInLibrary(Forbidden):
    # The same words for a match of another team and for a match that does not exist.
    def __init__(self) -> None:
        super().__init__("This match is not in the library of the team.")


class UngroundedAnswer(AssistantError):
    """The model's answer contained a number that is not in its tool results.

    The answer itself is not kept in the error: nothing unsupported travels on.
    """

    code = "ungrounded_answer"
    status = 502

    def __init__(self, ungrounded_numbers: int) -> None:
        super().__init__(
            "The assistant could not give an answer that is supported by the match "
            "statistics. Please ask again."
        )
        self.ungrounded_numbers = ungrounded_numbers
