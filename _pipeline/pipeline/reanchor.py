"""
Check an entry's box against its own text, and move it to the words that hold that text.

The LLM gave each entry word ids; on some pages they point at the wrong line (a
neighbour's, a row or two off, or nothing). Geometry cannot see that, the text can:
the words under the box should spell the entry's name. When they do not, look on
the page for the words that do, and take them only when exactly one place fits
and no entry whose box is right already holds them. Stdlib only, so it runs on the VPS.
"""
from __future__ import annotations

import difflib
import re
import unicodedata

from columns import LINE_GAP

_SPLIT = re.compile(r"[\s,;.:()&/\-]+")
# A word gap this many word heights wide separates columns (a run-together OCR line spans two).
COLUMN_GAP = 2.5
# A continuation line starts at least this many word heights right of the entry's first word.
INDENT = 0.5
MAX_CONTINUATION_LINES = 2


def norm(text: str | None) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in text if not unicodedata.combining(c)).lower())


def tokens(text: str | None) -> list[str]:
    return [t for t in (norm(p) for p in _SPLIT.split(text or "")) if t]


def same(token: str, text: str) -> bool:
    """Does an OCR word read as this token? Short tokens exactly, names with one letter wrong (Maap/Kaap)."""
    if token == text:
        return True
    if len(token) < 4 or abs(len(token) - len(text)) > 3:
        return False
    return difflib.SequenceMatcher(None, token, text).ratio() >= 0.75


def name_tokens(entry: dict) -> list[str]:
    return [t for t in tokens(entry.get("name")) if len(t) >= 4][:6]


def names_match(entry: dict, words: dict[str, dict]) -> bool | None:
    """Do the words of the entry spell its name? None when the name has no word of four letters."""
    wanted = name_tokens(entry)
    if not wanted:
        return None
    ids = [w for w in entry.get("word_ids") or [] if w in words]
    texts = [norm(words[w].get("text")) for w in ids]
    joined = "".join(texts)  # a name hyphenated over two lines
    hits = sum(t in joined or any(same(t, x) for x in texts) for t in wanted)
    if hits * 2 >= len(wanted):
        return True
    # A namesake: the surname is printed once above, the entry's own line opens with "(initials"
    # or "(Fa. de)" and holds the entry's house number.
    if not ids or not (words[ids[0]].get("text") or "").startswith("("):
        return False
    initials, number = norm(entry.get("initials")), norm(entry.get("address_number"))
    return bool(initials and initials[:2] in "".join(texts[:4]) or number and number in texts)


def _fields(entry: dict) -> tuple[set[str], set[str], set[str]]:
    name = set(tokens(entry.get("name"))) | set(tokens(entry.get("initials"))) | set(tokens(entry.get("name_prefix")))
    address = set(tokens(entry.get("address_street"))) | set(tokens(entry.get("address_number")))
    other = set(tokens(entry.get("occupation"))) | set(tokens(entry.get("phone"))) | set(tokens(entry.get("specialization")))
    return name, address, other


def _hit(text: str, wanted: set[str]) -> str | None:
    t = norm(text)
    if not t:
        return None
    return next((w for w in wanted if same(w, t)), None)


def _grow(line: list[dict], i: int, wanted: set[str], word_height: float) -> tuple[int, int]:
    """The run of words around line[i] that belong to the entry: matching words, bare punctuation,
    at most two unknown words between matches, never across a column gap."""
    def gap(a: dict, b: dict) -> float:
        return b["bbox"][0] - a["bbox"][2]

    lo = i
    while lo > 0 and gap(line[lo - 1], line[lo]) < COLUMN_GAP * word_height and (
            not norm(line[lo - 1].get("text")) or _hit(line[lo - 1].get("text"), wanted)):
        lo -= 1
    hi, unknown = i, 0
    for k in range(i + 1, len(line)):
        if gap(line[k - 1], line[k]) >= COLUMN_GAP * word_height:
            break
        if _hit(line[k].get("text"), wanted):
            hi, unknown = k, 0
        elif norm(line[k].get("text")):
            unknown += 1
            if unknown > 2:
                break
    return lo, hi


def _line_below(lines: list[list[dict]], y2: float, x1: float, word_height: float) -> tuple[list[dict], int] | None:
    """The first line under y2 with a word in the column that starts at x1, and that word's index."""
    best = None
    for line in lines:
        top = min(w["bbox"][1] for w in line)
        if not y2 - 0.3 * word_height <= top <= y2 + LINE_GAP * word_height:
            continue
        start = next((k for k, w in enumerate(line) if w["bbox"][2] > x1 - word_height), None)
        if start is None or line[start]["bbox"][0] > x1 + 4 * COLUMN_GAP * word_height:
            continue
        if best is None or top < best[0]:
            best = (top, line, start)
    return best and best[1:]


def candidates(entry: dict, lines: list[list[dict]], word_height: float) -> list[tuple[int, list[str]]]:
    """(score, word ids) for every place on the page where the entry's surname is printed.
    lines: the page's OCR lines, each a list of words left to right.
    Score: distinct entry tokens found, the house number twice."""
    name, address, other = _fields(entry)
    wanted = name | address | other
    surnames = name_tokens(entry)
    if not surnames:
        return []
    surname = max(surnames, key=len)
    number = set(tokens(entry.get("address_number")))
    found = []
    for line in lines:
        for i, w in enumerate(line):
            if not same(surname, norm(w.get("text"))):
                continue
            lo, hi = _grow(line, i, wanted, word_height)
            span = line[lo:hi + 1]
            x1, y2 = span[0]["bbox"][0], max(w["bbox"][3] for w in span)
            # Name-register style: street and number may follow on indented lines below.
            for _ in range(MAX_CONTINUATION_LINES):
                hits = {_hit(w.get("text"), wanted) for w in span}
                if not address or address <= hits:
                    break
                below = _line_below(lines, y2, x1, word_height)
                if not below:
                    break
                line_below, start = below
                if line_below[start]["bbox"][0] < x1 + INDENT * word_height:
                    break  # starts at the entry's own margin: the next entry
                if not any(_hit(w.get("text"), wanted) for w in line_below[start:start + 3]):
                    break
                _, end = _grow(line_below, start, wanted, word_height)
                span = span + line_below[start:end + 1]
                y2 = max(w["bbox"][3] for w in line_below[start:end + 1])
            hits = {_hit(w.get("text"), wanted) for w in span} - {None}
            found.append((len(hits) + len(hits & number), [w["id"] for w in span]))
    return found


def pick(entry: dict, lines: list[list[dict]], word_height: float, taken: set[str],
         merge_old: bool = True) -> list[str] | None:
    """The one place that fits the entry, or None. taken: words of entries whose box is right.
    Refused: fewer than two tokens found, a tie, or a better place that another entry holds.
    merge_old: keep old words that touch the new place (off where OCR lines run over two columns)."""
    found = sorted(candidates(entry, lines, word_height), key=lambda c: -c[0])
    if not found or found[0][0] < 2:
        return None
    free = [c for c in found if not taken & set(c[1])]
    if not free or free[0][0] < found[0][0]:
        return None
    if len(free) > 1 and free[1][0] == free[0][0]:
        return None
    got, old = free[0][1], entry.get("word_ids") or []
    if merge_old and set(got) & set(old):  # the old words were the entry's own, short of its name (or of an OCR line cut in two)
        return sorted(set(got) | (set(old) - taken))
    return got


def split_ids(entry: dict, ids: list[str], words: dict[str, dict]) -> tuple[list[str], list[str]]:
    """name_word_ids and address_word_ids within ids, by which field each word spells."""
    name, address, _ = _fields(entry)
    return ([w for w in ids if w in words and _hit(words[w].get("text"), name)],
            [w for w in ids if w in words and _hit(words[w].get("text"), address)])
