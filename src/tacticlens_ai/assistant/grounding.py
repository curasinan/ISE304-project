"""The number check: is every number of an answer a value of its tool results?

Requirement (notes on FR-24, FR-39 and NFR-13): "An answer is grounded when
every number in the answer appears in the tool results of that answer." This
module is that sentence as code. The rule in words:

1. The answer is brought to one way of writing: Unicode compatibility forms
   are resolved (full-width digits, superscripts, fractions), every decimal
   digit of any script becomes an ASCII digit, and invisible format characters
   (zero-width space, soft hyphen) are removed.
2. A team, player or statistic name of the tool results that contains digits
   may be written as it is ("Kartal 1923"): such names are taken out before
   numbers are searched. Only short names with whole numbers qualify.
3. A number is every run of digits, with one "." or "," and more digits when
   they follow directly. It counts wherever it stands: in a word (U19), as an
   ordinal (2nd), in a date or a score. A sign or a percent sign is not part of
   it. "," between digits is a decimal point; there are no thousands separators.
4. The sources are the ``value`` fields of the statistics in the tool results
   of this answer. Nothing else: not the question, not an identifier, not the
   reason of a result without data, not any other text of a tool result.
5. A number has a source when it equals the absolute value of a source value
   as a number (54.30 is 54.3; 3.6 has the source -3.6). No rounding and no
   arithmetic.

Knowingly not checked: numbers written as words, and whether a value is said
about the right team, player or statistic.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from tacticlens_ai.tools.schemas import Stat, ToolOutput

_NUMBER = re.compile(r"[0-9]+(?:[.,][0-9]+)?")
_DECIMAL = re.compile(r"[0-9][.,][0-9]")
# A name longer than this is a sentence, not a name.
_MAX_NAME_CHARS = 40


@dataclass(frozen=True)
class GroundingCheck:
    numbers: tuple[str, ...]  # every number of the answer, as written, each once
    ungrounded: tuple[str, ...]  # those that are no value of the tool results
    cited: tuple[Stat, ...]  # the statistics whose values the answer states

    @property
    def grounded(self) -> bool:
        return not self.ungrounded


def _plain(text: str) -> str:
    """One way of writing: ASCII digits, no compatibility forms, no invisible characters."""
    plain: list[str] = []
    for char in unicodedata.normalize("NFKC", text):
        category = unicodedata.category(char)
        if category == "Cf":
            continue
        plain.append(str(unicodedata.decimal(char)) if category == "Nd" else char)
    return "".join(plain)


def _names_with_digits(stats: Sequence[Stat]) -> list[str]:
    """Display names that may be repeated with their digits, longest first."""
    names = {
        _plain(text).strip()
        for stat in stats
        for text in (stat.name, stat.team, stat.player)
        if text
    }
    usable = [
        name
        for name in names
        if any(char.isdigit() for char in name)
        and len(name) <= _MAX_NAME_CHARS
        and not _DECIMAL.search(name)
    ]
    return sorted(usable, key=len, reverse=True)


def _magnitude(value: int | float | str) -> Decimal:
    return abs(Decimal(str(value).replace(",", ".")))


def check_grounding(answer: str, outputs: Sequence[ToolOutput]) -> GroundingCheck:
    """Compare the numbers of ``answer`` with the statistic values in ``outputs``."""
    stats = [stat for output in outputs if output.found for stat in output.stats]
    text = _plain(answer)
    for name in _names_with_digits(stats):
        text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)

    sources = {_magnitude(stat.value) for stat in stats}
    numbers: dict[str, Decimal] = {}
    for match in _NUMBER.finditer(text):
        numbers.setdefault(match.group(), _magnitude(match.group()))

    stated = set(numbers.values())
    cited: list[Stat] = []
    for stat in stats:
        if _magnitude(stat.value) in stated and stat not in cited:
            cited.append(stat)
    return GroundingCheck(
        numbers=tuple(numbers),
        ungrounded=tuple(written for written, value in numbers.items() if value not in sources),
        cited=tuple(cited),
    )
