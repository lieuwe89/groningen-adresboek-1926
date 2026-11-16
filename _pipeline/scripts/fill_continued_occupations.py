"""Give lists whose heading stands on an earlier page the occupation of that heading.

The LLM reads one page at a time, so two things get lost at a page break:
- a list that runs on from the previous page (Ofko Kaijer, p. 73, under TIMMERLIEDEN from p. 72) comes back as a
  group with "occupation_name": null and "continued_from_previous": true. It takes the name of the last named group.
- a sub-heading whose main heading is on an earlier page ("Bij de Arrondissements Regtbank" under DEURWAARDERS,
  "In Lakens …" under WINKELIERS) has no occupation word. It gets the main heading in front, in the form the book
  uses on the page where the main heading stands: "DEURWAARDERS. Bij …", "WINKELIERS in …".
Idempotent; run after the LLM export, before build_db.py. Rewrites only the pages it changes.

Usage:  ADRESBOEK_BOOK=1854 python scripts/fill_continued_occupations.py
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline.config import JSON_DIR  # noqa: E402

KEYS = ("occupation_name", "occupation_name_expanded")
# A main heading starts with a word in capitals; group 2 is what the book puts between it and a sub-heading.
MAIN = re.compile(r"^([A-ZÀ-Ý][A-ZÀ-Ý'\-]+(?: [A-ZÀ-Ý'\-()]+)*)(\. |, | |$)")


def fill(pages: list[dict]) -> list[tuple[int, int, str]]:
    """Fill groups in place; returns (page, entries, occupation) per changed group."""
    filled, last, main = [], None, None
    for page in pages:
        if page.get("section") != "occupation_register":
            continue
        for occ in page.get("occupations") or []:
            name = occ.get("occupation_name")
            if not name and occ.get("continued_from_previous") and last:
                occ.update({k: last.get(k) for k in KEYS})
            elif name and not MAIN.match(name) and main:
                sub = name if main[1] == ". " else name[0].lower() + name[1:]
                occ["occupation_name"] = f"{main[0]}{main[1] or ' '}{sub}"
            if occ.get("occupation_name") != name:
                filled.append((page.get("page_number"), len(occ.get("entries") or []), occ["occupation_name"]))
            if occ.get("occupation_name"):
                last = occ
                m = MAIN.match(occ["occupation_name"])
                main = m.groups() if m else main
    return filled


def _self_check() -> None:
    def page(n, *groups):
        return {"section": "occupation_register", "page_number": n, "occupations": [
            {"occupation_name": g, "continued_from_previous": g is None, "entries": [{"name": "X"}]} for g in groups]}
    pages = [page(1, "TIMMERLIEDEN", "DEURWAARDERS. Bij het Hof"), page(2, None, "Bij de Regtbank"),
             page(3, "WINKELIERS in Thee, enz"), page(4, "In Lakens", "SMEDEN (GROF- EN HOEF-)"), page(5, None)]
    assert fill(pages) == [(2, 1, "DEURWAARDERS. Bij het Hof"), (2, 1, "DEURWAARDERS. Bij de Regtbank"),
                           (4, 1, "WINKELIERS in Lakens"), (5, 1, "SMEDEN (GROF- EN HOEF-)")], fill(pages)
    assert fill(pages) == []  # idempotent
    assert MAIN.match("KOOPLIEDEN BINNENLANDS IN 'T KLEIN") and not MAIN.match("In IJzerwaren")


def main() -> None:
    _self_check()
    files = sorted(JSON_DIR.glob("*.json"))
    pages = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    filled = fill(pages)
    changed = {p for p, _, _ in filled}
    for f, page in zip(files, pages):
        if page.get("section") == "occupation_register" and page.get("page_number") in changed:
            f.write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")  # register pages are stored compact
    for p, n, occ in filled:
        print(f"p.{p}: {n} entries -> {occ}")
    print(f"{len(filled)} groups, {sum(n for _, n, _ in filled)} entries filled")


if __name__ == "__main__":
    main()
