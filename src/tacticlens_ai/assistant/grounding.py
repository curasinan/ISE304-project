"""The number check: is every number of an answer a value of its tool results?

Requirement (notes on FR-24, FR-39 and NFR-13): "An answer is grounded when
every number in the answer appears in the tool results of that answer." This
module is that sentence as code. The rule in words:

1. The answer is cleaned before it is checked and before it is shown
   (``presentable``): invisible format characters are removed (zero-width
   space, soft hyphen, direction overrides), so that the user reads the text
   that was checked.
2. A name from the tool results that contains digits may be written as it is
   ("Kartal 1923", "U19"). Only a text shaped like a name counts, and only its
   digits together with a neighbouring word of the name are let through.
3. A number is a run of the digits 0 to 9, with one "." or "," and more digits
   when they follow directly; ".5" is 0.5. A sign or a percent sign is not part
   of it. "," between digits is a decimal point: there are no thousands
   separators.
4. Never grounded, whatever the tool results hold: a numeral that is not one of
   the digits 0 to 9 (a superscript, a fraction, a circled or full-width
   digit); a number that touches a letter (2nd, U19, 12k); three or more
   numbers joined by hyphens (4-4-2); digit groups joined by a character that
   looks like a separator (12'000, 54·3); a number with a needless leading
   zero (007).
5. The sources are the ``value`` fields of the statistics in the tool results
   of this answer. Nothing else: not the question, not an identifier, not the
   reason of a result without data, not any other text of a tool result.
6. A number has a source when it equals the absolute value of a source value
   as a number (54.30 is 54.3; 3.6 has the source -3.6) and has no more
   decimals than that value, or two (12.000 is not 12). No rounding and no
   arithmetic.

Knowingly not checked: numbers written as words; what a number is said about
(which statistic, team, player, unit or part of the match); the sign and the
direction of a difference.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from tacticlens_ai.tools.schemas import Stat, ToolOutput

# Digits with an optional decimal part, or a decimal part alone at the start of a word.
_NUMBER = re.compile(r"(?<![\w.,])[.,][0-9]+|[0-9]+(?:[.,][0-9]+)?")
# Number shapes that are never a statistic: 4-4-2, and digit groups joined by a
# character that reads as a separator.
_SHAPES = re.compile(
    r"(?<![0-9.,])[0-9]+(?:-[0-9]+){2,}(?![.,]?[0-9])"
    r"|[0-9]+(?:[\u00b7\u201a\u066b\u066c'\u2019\u02bc_\u2044][0-9]+)+"
)
_DECIMAL = re.compile(r"[0-9][.,][0-9]")
_DIGITS = re.compile(r"[0-9]+")
# What a name does not contain: these make a text a statement ("3 goals; xG = 2").
_NOT_IN_A_NAME = frozenset("%=:;()[]{}<>")
_MAX_NAME_CHARS = 40
_MAX_NAME_DIGIT_GROUPS = 2
_MAX_NAME_DIGITS = 4
# After a name: not the rest of a number, and not a percent sign.
_NAME_END = r"(?![0-9]|[.,][0-9]|\s*%)"
# A written number may have this many decimals even when the value has fewer (9.80).
_FREE_DECIMALS = 2


@dataclass(frozen=True)
class GroundingCheck:
    numbers: tuple[str, ...]  # every number of the answer, as written, each once
    ungrounded: tuple[str, ...]  # those that are no value of the tool results
    cited: tuple[Stat, ...]  # the statistics whose values the answer states

    @property
    def grounded(self) -> bool:
        return not self.ungrounded


def presentable(text: str) -> str:
    """The text as it is checked and shown: composed letters, no invisible characters."""
    composed = unicodedata.normalize("NFC", text)
    return "".join(char for char in composed if unicodedata.category(char) != "Cf").strip()


def _checked(text: str) -> str:
    # Marks that sit on a character (a keycap, a strike-through) do not split a number.
    return "".join(
        char for char in presentable(text) if unicodedata.category(char) not in ("Mn", "Me")
    )


def _is_other_numeral(char: str) -> bool:
    """A character that states a number and is not one of the digits 0 to 9."""
    if char.isascii():
        return False
    if unicodedata.numeric(char, None) is not None:
        return True
    return any(part in "0123456789" for part in unicodedata.normalize("NFKC", char))


def _has_letter(text: str) -> bool:
    return any(char.isalpha() for char in text)


def _has_digit(text: str) -> bool:
    return any(char in "0123456789" for char in text)


def _shaped_like_a_name(text: str) -> bool:
    groups = _DIGITS.findall(text)
    return (
        len(text) <= _MAX_NAME_CHARS
        and _has_letter(text)
        and not _NOT_IN_A_NAME & set(text)
        and not _DECIMAL.search(text)
        and 1 <= len(groups) <= _MAX_NAME_DIGIT_GROUPS
        and all(len(group) <= _MAX_NAME_DIGITS for group in groups)
        and not any(_is_other_numeral(char) for char in text)
    )


def _name_patterns(stats: Sequence[Stat]) -> list[re.Pattern[str]]:
    """Patterns for the digits of names, each with a word of the name next to it."""
    fragments: set[tuple[str, ...]] = set()
    names = {
        _checked(text)
        for stat in stats
        for text in (stat.name, stat.unit, stat.team, stat.player)
        if text
    }
    for name in filter(_shaped_like_a_name, names):
        words = name.split()
        for index, word in enumerate(words):
            if not _has_digit(word):
                continue
            if _has_letter(word):
                fragments.add((word,))  # "U19", "1v1"
                continue
            for neighbour in (index - 1, index + 1):
                if 0 <= neighbour < len(words) and not _has_digit(words[neighbour]):
                    fragments.add(tuple(words[min(index, neighbour) : max(index, neighbour) + 1]))
    return [
        re.compile(
            r"(?<!\w)" + r"\s+".join(re.escape(word) for word in fragment) + _NAME_END,
            # In Python this flag also equates the four i letters of Turkish.
            re.IGNORECASE,
        )
        for fragment in sorted(fragments, key=lambda words: -sum(map(len, words)))
    ]


def _decimals(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group())


def check_grounding(answer: str, outputs: Sequence[ToolOutput]) -> GroundingCheck:
    """Compare the numbers of ``answer`` with the statistic values in ``outputs``."""
    stats = [stat for output in outputs if output.found for stat in output.stats]
    values = [Decimal(str(stat.value)) for stat in stats]
    text = _checked(answer)
    for pattern in _name_patterns(stats):
        text = pattern.sub(_blank, text)

    # (position, as written, the statistics it is a value of; none: no source)
    found: list[tuple[int, str, tuple[int, ...]]] = [
        (position, char, ()) for position, char in enumerate(text) if _is_other_numeral(char)
    ]
    for shape in _SHAPES.finditer(text):
        found.append((shape.start(), shape.group(), ()))
    text = _SHAPES.sub(_blank, text)
    for match in _NUMBER.finditer(text):
        written = match.group()
        whole, _, fraction = written.replace(",", ".").partition(".")
        touches_a_letter = text[match.start() - 1 : match.start()].isalpha() or (
            text[match.end() : match.end() + 1].isalpha()
        )
        sources: tuple[int, ...] = ()
        if not touches_a_letter and not (len(whole) > 1 and whole.startswith("0")):
            number = Decimal(f"{whole or '0'}.{fraction or '0'}")
            sources = tuple(
                index
                for index, value in enumerate(values)
                if abs(value) == number and len(fraction) <= max(_FREE_DECIMALS, _decimals(value))
            )
        found.append((match.start(), written, sources))

    numbers: dict[str, bool] = {}  # as written -> has a source
    cited: set[int] = set()
    for _, written, sources in sorted(found, key=lambda entry: entry[0]):
        numbers[written] = numbers.get(written, True) and bool(sources)
        cited.update(sources)
    once: list[Stat] = []
    for index, stat in enumerate(stats):
        if index in cited and stat not in once:
            once.append(stat)
    return GroundingCheck(
        numbers=tuple(numbers),
        ungrounded=tuple(written for written, grounded in numbers.items() if not grounded),
        cited=tuple(once),
    )
