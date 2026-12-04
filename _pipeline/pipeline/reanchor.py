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


# Digits the 1926 type and OCR mix up.
_OCR_DIGITS = [{"0", "6"}, {"0", "8"}, {"3", "8"}, {"1", "7"}, {"5", "6"}, {"0", "9"}]


# Initials the OCR mixes up (Dallinga (l.) for I.), folded together before comparing.
_OCR_LETTERS = str.maketrans("lfco", "ieee")


def _other_number(entry: dict, box: list[dict]) -> bool:
    """Does a box of at most three lines, for a person, hold house numbers, none of them the entry's?
    Digits only ("straat 66." and "66" agree). OCR adds a digit before or after (27a read as 527a,
    102a as 1027a) or misreads one that looks alike (136 as 130): those still agree."""
    own = re.findall(r"\d+", entry.get("address_number") or "")
    if not own or len({w["line_id"] for w in box}) > 3 or len(name_tokens(entry)) > 2:
        return False  # advertisements and firms: long, full of numbers (opening hours, years)

    def close(a: str, b: str) -> bool:
        return (a.startswith(b) or b.startswith(a) or a.endswith(b) or b.endswith(a)
                or len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1
                and all(x == y or {x, y} in _OCR_DIGITS for x, y in zip(a, b)))

    seen = [d for w in box for d in re.findall(r"\d+", w.get("text") or "")]
    return bool(seen) and not any(close(a, b) for a in own for b in seen)


def _own_initials(entry: dict) -> set[str]:
    initials = norm(entry.get("initials"))
    return {initials, initials + norm(entry.get("name_prefix"))} - {""}


def _other_initials(entry: dict, box: list[dict]) -> bool:
    """Does a person's box of at most three lines open with initials in brackets that are not the
    entry's ("Hasselt (S. van)" for Hasselt H. van)? "(Wed. G.)" and "G." agree: one holds the other."""
    own = _own_initials(entry)
    if not own or not box or len({w["line_id"] for w in box}) > 3 or len(name_tokens(entry)) > 2:
        return False
    bracket = re.search(r"\(([^)]*)\)", " ".join(w.get("text") or "" for w in box[:6]))
    if not bracket or not norm(bracket.group(1)):
        return False
    seen = norm(bracket.group(1)).translate(_OCR_LETTERS)
    return not any(seen in o.translate(_OCR_LETTERS) or o.translate(_OCR_LETTERS) in seen for o in own)


def _mangled_but_own(entry: dict, box: list[dict]) -> bool:
    """A surname OCR read badly ("Inlens (G.), Werkman, Oosterweg 132." for Jullens): the first word
    still looks half like it, the initials in brackets and the house number are the entry's to the letter."""
    own_digits = set(re.findall(r"\d+", entry.get("address_number") or ""))
    surnames = name_tokens(entry)
    if not box or not own_digits or not surnames:
        return False
    raw = " ".join(w.get("text") or "" for w in box)
    bracket = re.search(r"\(([^)]*)\)", " ".join(w.get("text") or "" for w in box[:6]))
    return (bool(bracket) and norm(bracket.group(1)) in _own_initials(entry)
            and own_digits <= set(re.findall(r"\d+", raw))
            and difflib.SequenceMatcher(None, max(surnames, key=len), norm(box[0].get("text"))).ratio() >= 0.5)


def _rest_confirms(entry: dict, box: list[dict], other_number: bool, other_initials: bool) -> bool:
    """One key misread ("Arkema (1.)" for I., "3828" for 3826) on a line where the other key is the
    entry's to the letter and every word of its street and occupation is printed: its own line."""
    if other_number and other_initials:
        return False
    texts = [norm(w.get("text")) for w in box]
    if other_number:
        bracket = re.search(r"\(([^)]*)\)", " ".join(w.get("text") or "" for w in box[:6]))
        if not bracket or norm(bracket.group(1)) not in _own_initials(entry):
            return False
    elif not set(re.findall(r"\d+", entry.get("address_number") or "")) <= set(re.findall(r"\d+", " ".join(texts))):
        return False
    rest = [t for t in tokens(entry.get("address_street")) + tokens(entry.get("occupation")) if len(t) >= 3]
    return bool(rest) and all(any(same(t, x) for x in texts) or t in "".join(texts) for t in rest)


def names_match(entry: dict, words: dict[str, dict]) -> bool | None:
    """Do the words of the entry spell its name? None when the name has no word of four letters."""
    wanted = name_tokens(entry)
    if not wanted:
        return None
    ids = [w for w in entry.get("word_ids") or [] if w in words]
    texts = [norm(words[w].get("text")) for w in ids]
    joined = "".join(texts)  # a name hyphenated over two lines
    hits = sum(t in joined or any(same(t, x) for x in texts) for t in wanted)
    box = [words[w] for w in ids]
    other_number, other_initials = _other_number(entry, box), _other_initials(entry, box)
    if (other_number or other_initials) and not _rest_confirms(entry, box, other_number, other_initials):
        return False  # a namesake's line: same surname, another house number or other initials
    if hits * 2 >= len(wanted) or _mangled_but_own(entry, [words[w] for w in ids]):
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


def _grow(line: list[dict], i: int, wanted: set[str], word_height: float, surname: str = "") -> tuple[int, int]:
    """The run of words around line[i] that belong to the entry: matching words, bare punctuation,
    at most two unknown words between matches, never across a column gap, and never over the
    surname printed again (the next entry: OCR sometimes runs two printed rows into one line)."""
    def gap(a: dict, b: dict) -> float:
        return b["bbox"][0] - a["bbox"][2]

    lo = i
    def again(w: dict) -> bool:
        return bool(surname) and same(surname, norm(w.get("text")))

    def ends_entry(w: dict) -> bool:  # "37." closes the entry before; a street-register number has no stop
        text = (w.get("text") or "").rstrip()
        return text[-1:] in ".," and any(c.isdigit() for c in text)

    while lo > 0 and gap(line[lo - 1], line[lo]) < COLUMN_GAP * word_height and not again(line[lo - 1]) and not ends_entry(line[lo - 1]) and (
            not norm(line[lo - 1].get("text")) or _hit(line[lo - 1].get("text"), wanted)):
        lo -= 1
    hi, unknown = i, 0
    for k in range(i + 1, len(line)):
        if gap(line[k - 1], line[k]) >= COLUMN_GAP * word_height or again(line[k]):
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


def _bracket(line: list[dict], lo: int, hi: int, word_height: float) -> tuple[int, str]:
    """Initials in brackets that open in or right after line[lo:hi+1] belong to the name before them:
    the index of the closing word (hi when there is none) and the bracket's text, normalized."""
    for k in range(lo, min(hi + 2, len(line))):
        if not (line[k].get("text") or "").startswith("("):
            continue
        for m in range(k, min(k + 4, len(line))):
            if m > k and line[m]["bbox"][0] - line[m - 1]["bbox"][2] >= COLUMN_GAP * word_height:
                break
            if ")" in (line[m].get("text") or ""):
                return max(hi, m), norm(" ".join(w.get("text") or "" for w in line[k:m + 1]))
        break
    return hi, ""


def candidates(entry: dict, lines: list[list[dict]], word_height: float) -> list[tuple[int, list[str], bool]]:
    """(score, word ids, exact) for every place on the page that may hold the entry: where its
    surname is printed, and (namesakes, printed under a surname given once) where a line opens with
    its own initials in brackets and holds its house number.
    lines: the page's OCR lines, each a list of words left to right.
    Score: distinct entry tokens found, the house number twice, initials in brackets that equal
    the entry's two more. exact: anchored on a word that reads as the surname letter for letter,
    with no initials in brackets that differ from the entry's."""
    name, address, other = _fields(entry)
    wanted = name | address | other
    surnames = name_tokens(entry)
    if not surnames:
        return []
    surname = max(surnames, key=len)
    number = set(tokens(entry.get("address_number")))
    own = _own_initials(entry)
    found: dict[tuple[str, ...], tuple[int, list[str], bool]] = {}
    for line in lines:
        for i, w in enumerate(line):
            text = norm(w.get("text"))
            by_name = same(surname, text)
            if not by_name and not (number and (w.get("text") or "").startswith("(")):
                continue
            lo, hi = _grow(line, i, wanted, word_height, surname)
            hi, bracket = _bracket(line, lo, hi, word_height)
            if not by_name and (lo != i or bracket not in own):
                continue
            if not by_name and i > 0 and w["bbox"][0] - line[i - 1]["bbox"][2] < COLUMN_GAP * word_height and \
                    difflib.SequenceMatcher(None, surname, norm(line[i - 1].get("text"))).ratio() >= 0.5:
                lo = i - 1  # the surname, read badly by OCR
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
            if not by_name and not hits & number:
                continue
            score = len(hits) + len(hits & number) + 2 * (bracket in own)
            ids = [w["id"] for w in span]
            if found.get(tuple(ids), (-1,))[0] < score:
                found[tuple(ids)] = (score, ids, by_name and text == surname and (not bracket or not own or bracket in own))
    return list(found.values())


def pick(entry: dict, lines: list[list[dict]], word_height: float, taken: set[str],
         merge_old: bool = True) -> list[str] | None:
    """The one place that fits the entry, or None. taken: words of entries whose box is right.
    Refused: fewer than two tokens found (unless the surname is printed exactly once on the page),
    a tie, or a better place that another entry holds.
    merge_old: keep old words that touch the new place (off where OCR lines run over two columns)."""
    found = sorted(candidates(entry, lines, word_height), key=lambda c: -c[0])
    if not found or found[0][0] < 2 and not (len(found) == 1 and found[0][2]):
        return None
    free = [c for c in found if not taken & set(c[1])]
    if not free or free[0][0] < found[0][0]:
        return None
    if len(free) > 1 and free[1][0] == free[0][0]:
        return None
    got, old = free[0][1], entry.get("word_ids") or []
    if merge_old and set(got) & set(old):  # the old words were the entry's own, short of its name (or of an OCR line cut in two)
        # never above the new place: an entry starts at its surname (page 0429: the line above was the namesake's)
        top = {w["id"]: w["bbox"][1] for line in lines for w in line}
        first = min(top[w] for w in got)
        return sorted(set(got) | {w for w in set(old) - taken if top.get(w, first) >= first - 0.5 * word_height})
    return got


def rows_of(words: dict[str, dict], word_height: float) -> list[list[dict]]:
    """The page's OCR lines as printed rows, each left to right. OCR sometimes puts two rows under
    one line id; sorted by x their words would interleave, so a line splits where word centres
    jump more than half a word height."""
    lines: dict[str, list[dict]] = {}
    for w in words.values():
        lines.setdefault(w["line_id"], []).append(w)
    rows = []
    for line in lines.values():
        line.sort(key=lambda w: w["bbox"][1] + w["bbox"][3])
        row = [line[0]]
        for prev, w in zip(line, line[1:]):
            if (w["bbox"][1] + w["bbox"][3] - prev["bbox"][1] - prev["bbox"][3]) / 2 > 0.5 * word_height:
                rows.append(row)
                row = []
            row.append(w)
        rows.append(row)
    return [sorted(r, key=lambda w: w["bbox"][0]) for r in rows]


def split_ids(entry: dict, ids: list[str], words: dict[str, dict]) -> tuple[list[str], list[str]]:
    """name_word_ids and address_word_ids within ids, by which field each word spells."""
    name, address, _ = _fields(entry)
    return ([w for w in ids if w in words and _hit(words[w].get("text"), name)],
            [w for w in ids if w in words and _hit(words[w].get("text"), address)])
