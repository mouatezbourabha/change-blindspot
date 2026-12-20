"""Shows messages in the language of the user.

The engine writes English everywhere: in reports, in the history, and for coding agents. Sentences
are translated when they are shown, by recognising the pattern they follow. An unknown sentence
stays in English, so that a missing translation never hides a message.
"""

from __future__ import annotations

import locale
import os
import re
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Literal, cast

from .fr import CODES, FRENCH, VERBS

Language = Literal["en", "fr"]
VARIABLE = "BLINDSPOT_LANG"
_language: ContextVar[Language] = ContextVar("language", default="en")

# Fields of the API that hold sentences. Names, paths and codes are elsewhere.
SENTENCES = frozenset(
    {
        "detail", "details", "evidence", "explanation", "limitations", "message",
        "missing_information", "reason", "recommendations", "summary", "title",
    }
)  # fmt: skip


def detect() -> Language:
    """``BLINDSPOT_LANG`` if set, otherwise the language of the system."""
    chosen = os.environ.get(VARIABLE, "").lower()
    if not chosen:
        try:
            chosen = (locale.getlocale()[0] or "").lower()
        except ValueError:
            chosen = ""
    return "fr" if chosen.startswith(("fr", "french")) else "en"


def set_language(language: Language) -> None:
    _language.set(language)


def current() -> Language:
    return _language.get()


class _Value(str):
    """``{0}`` inserts the value, ``{0:t}`` its translation."""

    __slots__ = ()

    def __format__(self, specification: str) -> str:
        return _french(str(self)) if specification == "t" else str(self)


def _pattern(template: str) -> re.Pattern[str]:
    parts = [re.escape(p) for p in template.split("{}")]
    return re.compile("(.+?)".join(parts).replace("(.+?)$", "(.+)"), re.DOTALL)


# The most specific patterns first: those with the most text of their own.
_PATTERNS = sorted(
    ((_pattern(t), f) for t, f in FRENCH.items() if "{}" in t),
    key=lambda p: -len(p[0].pattern.replace("(.+?)", "")),
)
_STEP = re.compile(
    rf"(?:(?P<source>.+?) )?(?P<verb>{'|'.join(map(re.escape, VERBS))}) "
    r"(?P<target>.+) \((?P<place>[^()]+:\d+)\)"
)
_TEST = re.compile(r'^test "(.*)"$', re.DOTALL)


def translate(text: str) -> str:
    """Translate a sentence, or every line of a longer text."""
    return text if current() == "en" else _french(text)


@lru_cache(maxsize=20_000)
def _french(text: str) -> str:
    if text in FRENCH:
        return FRENCH[text]
    if text in CODES:
        return CODES[text]
    if chain := _french_chain(text):
        return chain
    for pattern, french in _PATTERNS:
        if match := pattern.fullmatch(text):
            return french.format(*(_Value(g) for g in match.groups()))
    return text


def _french_chain(text: str) -> str | None:
    """``a calls b (x.ts:1), which uses c (y.ts:2)``."""
    if "(" not in text:
        return None
    past = "In the old version, "
    steps = [_STEP.fullmatch(s) for s in text.removeprefix(past).split(", which ")]
    if not all(steps) or not steps[0] or not steps[0]["source"]:
        return None
    parts = [f"{VERBS[s['verb']]} {_named(s['target'])} ({s['place']})" for s in steps if s]
    chain = f"{_named(steps[0]['source'])} {', qui '.join(parts)}"
    return f"Dans l'ancienne version, {chain}" if text.startswith(past) else chain


def _named(name: str) -> str:
    match = _TEST.match(name)
    return f"le test « {match[1]} »" if match else name


LINE = re.compile(r"^(\s*(?:- |\d+\. )?)(.*?)(\s*)$")


def translate_lines(text: str) -> str:
    """Translate the output of a command, keeping its layout."""
    if current() == "en":
        return text
    result: list[str] = []
    for line in text.split("\n"):
        match = LINE.match(line)
        if not match or not match[2]:
            result.append(line)
            continue
        body = _french(match[2])
        if body == match[2]:
            body = _french_columns(body)
        result.append(match[1] + body + match[3])
    return "\n".join(result)


_FACTOR = re.compile(r"([\d.]+/[\d.]+\s+)(\w+): (.+)")
_NOTE = re.compile(r"\w+: (.+)")
_CASE = re.compile(r"(.+\.) \(([^()]+:\d+)\)")
_CODE = re.compile(rf"(.*?)\b({'|'.join(CODES)})$")


def _french_columns(line: str) -> str:
    """Lines made of several parts, only some of which are sentences."""
    if match := _FACTOR.fullmatch(line):
        return f"{match[1]}{_french(match[2])} : {_french(match[3])}"
    if (match := _NOTE.fullmatch(line)) and (note := _french(match[1])) != match[1]:
        return note
    if match := _CASE.fullmatch(line):
        return f"{_french(match[1])} ({match[2]})"
    if match := _CODE.fullmatch(line):
        return match[1] + CODES[match[2]]
    return line


def localize(value: Any, key: str = "") -> Any:
    """Translate the sentences of a JSON value."""
    if isinstance(value, dict):
        items = cast("dict[str, Any]", value)
        return {k: localize(v, k) for k, v in items.items()}
    if isinstance(value, list):
        return [localize(v, key) for v in cast("list[Any]", value)]
    if isinstance(value, str) and key in SENTENCES:
        return translate(value)
    return value
