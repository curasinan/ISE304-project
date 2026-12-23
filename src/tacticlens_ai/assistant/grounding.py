"""The number check: is every number of an answer a value of its tool results?

Requirement (notes on FR-24, FR-39 and NFR-13): "An answer is grounded when
every number in the answer appears in the tool results of that answer." This
module is that sentence as code. The rule in words:

1. The answer is cleaned before it is checked and before it is shown
   (``presentable``): characters that a reader does not see (zero-width space,
   soft hyphen, control characters), marks that sit on anything but a letter and
   small digits above a letter are removed. The user reads the text that was
   checked.
2. The digits of a team or player name may be written where they cannot be read
   as a statistic: a founding year together with a neighbouring word of the name
   ("Kartal 1923"), an age group ("U19", "U-17"), and a number in front of the
   name together with its next word ("24 Erzincanspor"). Any other digit of a
   name (a shirt number, "Kartal 2") reads like a count and needs a source.
3. A number is a run of the digits 0 to 9, with one "." or "," and more digits
   when they follow directly; ".5" is 0.5. A sign or a percent sign is not part
   of it. "," between digits is a decimal point: there are no thousands
   separators.
4. Never grounded, whatever the tool results hold: a numeral that is not one of
   the digits 0 to 9 (a superscript, a fraction, a circled or full-width digit,
   a die); a number that touches a letter (2nd, 12k); three or more numbers
   joined by hyphens or dashes (4-4-2); digit groups joined by a character that
   is no ordinary joiner and can look like a separator (12'000, 54·3); a number
   with a needless leading zero (007).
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
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from tacticlens_ai.tools.schemas import Stat, ToolOutput

# Digits with an optional decimal part, or a decimal part alone at the start of a word.
_NUMBER = re.compile(r"(?<![\w.,])[.,][0-9]+|[0-9]+(?:[.,][0-9]+)?")
_DASHES = "\\-\u2010-\u2015\u2212\ufe58\ufe63\uff0d"
# Number shapes that are never a statistic: 4-4-2 (with or without spaces around the
# dashes, but the same way each time), and digit groups joined by one character that is
# neither a decimal point nor one of the joiners people write between two values.
_SHAPES = re.compile(
    rf"(?<![0-9.,])[0-9]+( ?[{_DASHES}] ?)[0-9]+(?:\1[0-9]+)+(?![.,]?[0-9])"
    rf"|(?<![0-9])[0-9]+(?:(?:[^\w\s.,{_DASHES}/:;()=+*|<>~&]|_)[0-9]+)+"
)
# Characters that are never shown: format, surrogate, private use and unassigned.
_NOT_SHOWN = frozenset({"Cf", "Cs", "Co", "Cn"})
# Numerals by their picture: keycap ten, hundred points, the six faces of a die.
_PICTURES = frozenset("\U0001f51f\U0001f4af\u2680\u2681\u2682\u2683\u2684\u2685")

_AGE_GROUP = re.compile(r"[Uu]-?[0-9]{1,2}")
_YEAR = re.compile(r"(?:1[89]|20)[0-9]{2}")
_IN_FRONT = re.compile(r"[0-9]{1,4}")
_MIN_LETTERS_AFTER_NUMBER = 4  # "24 Erzincanspor", but not "3 gol"
# Around a name: no other letter or digit (an s is allowed: "the U19s"), not the rest of a
# number, and no percent sign unless it opens the next value ("Kartal 1923 %54,3").
_BEFORE_NAME = r"(?<![^\W_])(?<![0-9][.,])"
_AFTER_NAME = r"(?=s?(?![^\W_]))(?![.,][0-9])(?!\s*%(?!\s*[0-9.,]))"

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
    """The text as it is checked and shown: composed letters, nothing invisible."""
    kept: list[str] = []
    on_a_letter = False
    for char in unicodedata.normalize("NFC", text):
        category = unicodedata.category(char)
        if category in _NOT_SHOWN or (category == "Cc" and char not in "\n\t"):
            continue
        if category.startswith("M"):
            # A mark on a digit, or a small digit above a letter, would change what is read
            # and not what is checked.
            if not on_a_letter or "DIGIT" in unicodedata.name(char, ""):
                continue
        else:
            on_a_letter = char.isalpha()
        kept.append(char)
    return unicodedata.normalize("NFC", "".join(kept)).strip()


def _is_other_numeral(char: str) -> bool:
    """A character that states a number and is not one of the digits 0 to 9."""
    if char.isascii():
        return False
    if unicodedata.numeric(char, None) is not None or char in _PICTURES:
        return True
    return any(part in "0123456789" for part in unicodedata.normalize("NFKC", char))


def _is_letter(char: str) -> bool:
    """Also a letter in another form: a circled, raised or full-width k."""
    return any(part.isalpha() for part in unicodedata.normalize("NFKC", char))


def _is_word(text: str) -> bool:
    """A word of a name without any number in it."""
    return any(char.isalpha() for char in text) and not any(
        char in "0123456789" or _is_other_numeral(char) for char in text
    )


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group())


def _blank_if_written_as_a_name(match: re.Match[str]) -> str:
    """ "24 Erzincanspor" is a name; "24 passes" stays a count, whatever a name says."""
    return _blank(match) if match.group("initial").isupper() else match.group()


def _names_with_digits(
    stats: Sequence[Stat],
) -> list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]]:
    """Patterns for the parts of team and player names whose digits may be written."""
    parts: set[tuple[str, ...]] = set()
    numbered: set[tuple[str, str]] = set()
    for name in {presentable(text) for stat in stats for text in (stat.team, stat.player) if text}:
        words = name.split()
        for index, word in enumerate(words):
            if _AGE_GROUP.fullmatch(word):
                parts.add((word,))
            elif _YEAR.fullmatch(word):
                if index > 0 and _is_word(words[index - 1]):
                    parts.add((words[index - 1], word))
                if index + 1 < len(words) and _is_word(words[index + 1]):
                    parts.add((word, words[index + 1]))
            elif index == 0 and len(words) > 1 and _IN_FRONT.fullmatch(word):
                following = words[1]
                letters = sum(char.isalpha() for char in following)
                if (
                    _is_word(following)
                    and following[0].isalpha()
                    and letters >= _MIN_LETTERS_AFTER_NUMBER
                ):
                    numbered.add((word, following))
    # In Python IGNORECASE also equates the four i letters of Turkish.
    patterns: list[tuple[re.Pattern[str], Callable[[re.Match[str]], str]]] = [
        (
            re.compile(
                _BEFORE_NAME + r"\s+".join(re.escape(word) for word in part) + _AFTER_NAME,
                re.IGNORECASE,
            ),
            _blank,
        )
        for part in sorted(parts)
    ]
    patterns += [
        (
            re.compile(
                rf"{_BEFORE_NAME}{number}\s+(?P<initial>{re.escape(word[0])})"
                rf"{re.escape(word[1:])}{_AFTER_NAME}",
                re.IGNORECASE,
            ),
            _blank_if_written_as_a_name,
        )
        for number, word in sorted(numbered)
    ]
    return patterns


def _decimals(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def check_grounding(answer: str, outputs: Sequence[ToolOutput]) -> GroundingCheck:
    """Compare the numbers of ``answer`` with the statistic values in ``outputs``."""
    stats = [stat for output in outputs if output.found for stat in output.stats]
    values = [Decimal(str(stat.value)).copy_abs() for stat in stats]
    text = presentable(answer)
    for pattern, replace in _names_with_digits(stats):
        text = pattern.sub(replace, text)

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
        touches_a_letter = _is_letter(text[match.start() - 1 : match.start()]) or _is_letter(
            text[match.end() : match.end() + 1]
        )
        sources: tuple[int, ...] = ()
        if not touches_a_letter and not (len(whole) > 1 and whole.startswith("0")):
            number = Decimal(f"{whole or '0'}.{fraction or '0'}")
            sources = tuple(
                index
                for index, value in enumerate(values)
                if value == number and len(fraction) <= max(_FREE_DECIMALS, _decimals(value))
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
