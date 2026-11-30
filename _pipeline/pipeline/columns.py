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
