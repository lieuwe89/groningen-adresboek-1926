"""
Keep a street-register entry inside its own column.

OCR lines are per column, but word ids run across the columns of a printed
line, so an LLM id range can pick up a line from the neighbouring column
(Groenhof on page 0682 took "H. A. Benes." and spanned the whole page).
Stdlib only: also used by scripts/fix_column_bleed.py on the VPS.
"""

# Street-register columns start ~0.28 page widths apart; continuation lines of
# one entry stay within ~0.2 of its first line (measured over all 1926 pages).
COLUMN_WINDOW = 0.22
_ID_FIELDS = ("word_ids", "name_word_ids", "address_word_ids")


def line_x1_by_word(words) -> dict[str, int]:
    """(word_id, x1, line_id) triples -> word_id: left edge of its OCR line."""
    words = list(words)
    line_x1: dict[str, int] = {}
    for _, x1, line_id in words:
        line_x1[line_id] = min(line_x1.get(line_id, x1), x1)
    return {wid: line_x1[line_id] for wid, _, line_id in words}


def drop_other_column_words(entry: dict, line_x1: dict[str, int], page_width: int) -> int:
    """Drop word ids on lines in another column, in place. Returns the number dropped."""
    known = [w for w in entry.get("word_ids") or [] if w in line_x1]
    if not known:
        return 0
    anchors = [w for f in ("address_word_ids", "name_word_ids") for w in entry.get(f) or [] if w in known] or known
    window = COLUMN_WINDOW * page_width
    # The column holding most name/address words wins; ties go to the leftmost line.
    column_x = max(sorted({line_x1[w] for w in known}),
                   key=lambda x: sum(abs(line_x1[w] - x) <= window for w in anchors))
    off = {w for w in known if abs(line_x1[w] - column_x) > window}
    if off:
        for f in _ID_FIELDS:
            if entry.get(f):
                entry[f] = [w for w in entry[f] if w not in off]
    return len(off)


# Lines of one entry sit ~1 word height apart; a skipped line makes the gap ~3.
# 2.5 keeps consecutive lines (also in larger type) and stops at anything further.
LINE_GAP = 2.5
# Name register: two columns ~0.42 page widths apart, continuation lines indented ~0.04.
NAME_COLUMN_WINDOW = 0.25
# A line set this much larger than body type belongs to an advertisement.
AD_TYPE = 1.6
# Body type is 5-7 per mille of the page height; a page full of advertisements has a larger median.
BODY_TYPE = 0.007

# An entry is one to three lines. From five on, the LLM gave an id range that runs over its neighbours.
BLOWN_UP = 5


def _name_in_capitals(entry: dict) -> bool:
    name = entry.get("name") or ""
    return name.isupper() and sum(c.isalpha() for c in name) > 3


def drop_lines_of_others(entries: list[dict], words: dict[str, dict]) -> int:
    """Take from a blown-up entry the lines that a much smaller entry on the page also claims, in place.

    "Bekkering (H.)" on page 0146 listed 48 lines, the whole column of namesakes below it; each
    of those lines is also the one or two lines of its own entry. A line goes to the smaller
    claim when that entry has at most half as many lines. The first line that holds the longest
    word of the entry's name stays in any case (a duplicate entry may claim it too). An entry
    that would lose every line is left alone, and so are advertisements. Returns the number of
    entries changed.
    """
    claims = [{words[w]["line_id"] for w in e.get("word_ids") or [] if w in words} for e in entries]
    smallest: dict[str, int] = {}
    for lines in claims:
        for line in lines:
            smallest[line] = min(smallest.get(line, len(lines)), len(lines))
    changed = 0
    for entry, lines in zip(entries, claims):
        if len(lines) < BLOWN_UP or _name_in_capitals(entry):
            continue
        key = max((entry.get("name") or "").lower().split(), key=len, default="")
        own = next((words[w]["line_id"] for w in entry.get("word_ids") or []
                    if w in words and len(key) > 3 and key in (words[w].get("text") or "").lower()), None)
        theirs = {line for line in lines if smallest[line] * 2 <= len(lines) and line != own}
        if not theirs or theirs == lines:
            continue
        for f in _ID_FIELDS:
            if entry.get(f):
                entry[f] = [w for w in entry[f] if w not in words or words[w]["line_id"] not in theirs]
        changed += 1
    return changed


def drop_far_lines(entry: dict, words: dict[str, dict], page_width: int, word_height: float,
                   column_window: float | None = None) -> int:
    """Drop word ids on lines that do not hang together with the entry's own lines, in place.

    The LLM sometimes names a word elsewhere on the page (an initial, a house number, the
    page number, the surname printed once above a run of namesakes), and the entry box then
    runs from that word to the entry. Lines hang together when they are within LINE_GAP of
    each other (and, with column_window, start within that share of the page width). The
    entry keeps one group: the one of two or more words that holds its surname, else the
    one with most words. Advertisements (name in capitals, or large type) are left alone:
    their lines are spread out on purpose.

    words: word_id -> {"bbox": [x1, y1, x2, y2], "line_id", "text"}; word_height: body type
    (page median, capped at BODY_TYPE x page height by the caller). Returns the number dropped.
    """
    name = entry.get("name") or ""
    if _name_in_capitals(entry):
        return 0
    known = [w for w in entry.get("word_ids") or [] if w in words]
    anchors = {w for f in ("address_word_ids", "name_word_ids") for w in entry.get(f) or []}
    lines: dict[str, dict] = {}
    for wid in known:
        w = words[wid]
        x1, y1, _, y2 = w["bbox"]
        line = lines.setdefault(w["line_id"], {"x1": x1, "y1": y1, "y2": y2, "n": 0, "anchors": 0, "text": ""})
        line["x1"], line["y1"], line["y2"] = min(line["x1"], x1), min(line["y1"], y1), max(line["y2"], y2)
        line["n"] += 1
        line["anchors"] += wid in anchors
        line["text"] += " " + (w.get("text") or "").lower()
    if len(lines) < 2:
        return 0

    def near(a: dict, b: dict) -> bool:
        if column_window is not None and abs(a["x1"] - b["x1"]) > column_window * page_width:
            return False
        gap = max(a["y1"] - b["y2"], b["y1"] - a["y2"])
        return gap <= LINE_GAP * max(word_height, a["y2"] - a["y1"], b["y2"] - b["y1"])

    groups: list[list[dict]] = []
    for line in lines.values():
        joined = [g for g in groups if any(near(line, m) for m in g)]
        groups = [g for g in groups if all(g is not j for j in joined)] + [[line] + [m for g in joined for m in g]]
    surname = name.split()[-1].lower() if name.split() else None  # "de Vries" -> "vries"

    def score(group: list[dict]) -> tuple:
        n = sum(l["n"] for l in group)
        return (n >= 2 and bool(surname) and any(surname in l["text"] for l in group), n, sum(l["anchors"] for l in group))

    own = max(groups, key=score)
    if any(l["y2"] - l["y1"] > AD_TYPE * word_height for l in own):
        return 0
    keep = {id(l) for l in own}
    off = {w for w in known if id(lines[words[w]["line_id"]]) not in keep}
    if off:
        for f in _ID_FIELDS:
            if entry.get(f):
                entry[f] = [w for w in entry[f] if w not in off]
    return len(off)
