"""Convert wijk addresses (wijk letter + number, pre-1899 Groningen) to modern addresses via Grunnlink.

Reads output/json/*.json (occupation_register pages), asks
https://grunnlink.lieuwejongsma.nl/api/omnummering once per unique wijk+number
(cached on disk, so re-runs are free) and writes output/omnummering/addresses.csv,
one row per entry.

status:  house        one modern house number
         ambiguous    several modern house numbers (old house split up)
         street_only  Grunnlink knows the street, not the number
         none         not found
street_check: "ok" / "differs" — the book prints the street too, so a mismatch
with Grunnlink's street flags a wrong reading or an earlier renumbering of the wijk.
side: the quay side Grunnlink reads from the Omnummerboek ("noordzijde"); each side had its own house numbers.
parcel1832 / parcel_certainty: the parcel of the 1832 cadastre Grunnlink gives for the wijk number ("K 865"),
found through the population registers of 1830/1840 and the owner tables ("owner"), or counted on from such a
number ("run"). Where the answer has none, a quay house takes the yard of Grunnlink's quay table (row-level
parcel1832, method on https://grunnlink.lieuwejongsma.nl/omnummering/kades): "quay" on a fixed point, "quay-run"
counted between two fixed points, "quay-shared" the yard of the other number on the same wijk number; the yard is
"this one or the adjoining one". With several quay rows the weakest certainty wins.

Usage:  ADRESBOEK_BOOK=1854 python scripts/omnummer_wijkadressen.py [YEAR=1854] [--refresh-sides]
  --refresh-sides  ask Grunnlink again for every cached wijk number with a quay row (a row with a side), so
                   cache.json picks up the yards of the quay table. Needed once after Grunnlink changes that
                   table; match_kadaster_1832.py stops with this hint while the cache has none.
"""

import csv
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline.config import JSON_DIR, OUTPUT_DIR  # noqa: E402

API = "https://grunnlink.lieuwejongsma.nl/api/omnummering"
OUT = OUTPUT_DIR / "omnummering"
CACHE = OUT / "cache.json"


def lookup(wijk: str, number: str, cache: dict) -> dict:
    key = f"{wijk} {number}"
    if key not in cache:
        url = API + "?" + urllib.parse.urlencode({"epoch": "1822", "wijk": wijk, "number": number})
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                cache[key] = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 400:  # 400 = Grunnlink rejects the input (misread wijk/number); anything else: stop, re-run resumes
                raise
            cache[key] = {"results": [], "notes": ["rejected_by_grunnlink"]}
        time.sleep(0.1)  # be polite to our own server
    return cache[key]


def year_hits(data: dict, year: int = 1854) -> list:
    """The answer's rows with a street that were valid in `year`."""
    return [r for r in data.get("results", []) if r.get("street")
            and r.get("period", {}).get("from", 0) <= year < r.get("period", {}).get("until", 9999)]


QUAY_CERTAINTY = ("quay", "quay-run", "quay-shared")  # strongest first


def quay_parcel(hits: list) -> tuple[str, str] | None:
    """(parcel, certainty) from the quay rows' own parcel1832, or None.

    Every quay row (one with a side) must name a yard, all the same one; a side-street row without a yard does not
    block it (A 210 = Spilsluizen Z.Z. 9 + Tweede Drift 5). A pair by 'sequence' only is too weak to place.
    """
    quay = [r for r in hits if r.get("side")]
    parcels = [r.get("parcel1832") or {} for r in quay]
    yards = {(str(p.get("sectie")), str(p.get("perceel"))) for p in parcels}
    if (not quay or len(yards) != 1 or not all(p.get("sectie") and p.get("perceel") for p in parcels)
            or any((r.get("paired") or {}).get("certainty") == "sequence" for r in hits)):
        return None
    unknown = {p.get("certainty") for p in parcels} - set(QUAY_CERTAINTY)
    assert not unknown, f"Grunnlink gives a quay certainty this script does not know: {unknown}"
    return " ".join(yards.pop()), max((p["certainty"] for p in parcels), key=QUAY_CERTAINTY.index)


def norm(street: str) -> str:
    s = (street or "").lower()
    s = re.sub(r"^(o\.|n\.|r\.|gr\.|kl\.|oude|nieuwe|groote|grote|kleine|gedempte|buiten|voor|bij de|bij het|bij|op de|achter de|achter)\s+", "", s)
    for a, b in (("sch", "s"), ("oo", "o"), ("ee", "e"), ("aa", "a"), ("uu", "u"), ("ij", "y"), ("k", "c")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]", "", s)


def same_street(book: str, modern: str) -> bool:
    a, b = norm(book), norm(modern)
    return bool(a and b) and (a[:5] in b or b[:5] in a or SequenceMatcher(None, a, b).ratio() > 0.75)


def main(year: int, refresh_sides: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    q = lambda n, p=None, **k: {"side": "zuidzijde", "newNumber": n, "parcel1832": p and dict(zip(("sectie", "perceel", "certainty"), p.split())), **k}
    assert quay_parcel([q("9", "G 983 quay"), {"newNumber": "5"}]) == ("G 983", "quay")  # side-street row without a yard
    assert quay_parcel([q("10", "G 984 quay"), q("11", "G 984 quay-run")]) == ("G 984", "quay-run")
    assert quay_parcel([q("10", "G 984 quay"), q("11", "G 984 quay-shared")]) == ("G 984", "quay-shared")
    assert quay_parcel([q("10", "G 984 quay"), q("11", "G 987 quay-run")]) is None  # two yards
    assert quay_parcel([q("10", "G 984 quay"), q("11")]) is None  # a quay row without a yard
    assert quay_parcel([q("1", "F 145 quay", paired={"certainty": "sequence"})]) is None
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    if refresh_sides:
        stale = [k for k, v in cache.items() if any(r.get("side") for r in (v or {}).get("results", []))]
        print(f"--refresh-sides: asking Grunnlink again for {len(stale)} wijk numbers with a quay row")
        for k in stale:
            del cache[k]
    rows, stats = [], Counter()
    try:
        for f in sorted(JSON_DIR.glob("*.json")):
            page = json.loads(f.read_text(encoding="utf-8"))
            for occ in page.get("occupations") or []:
                for e in occ.get("entries") or []:
                    wijk, number = (e.get("address_wijk") or "").strip().upper(), (e.get("address_number") or "").strip().rstrip(".")
                    while wijk and (number.upper() + " ").startswith(wijk + " "):  # apply_omnummering.py already put the wijk letter in front
                        number = number[len(wijk) + 1:]
                    row = {"uid": e.get("uid"), "scan": f.stem, "name": e.get("name"), "book_street": e.get("address_street"),
                           "wijk": wijk, "number": number, "status": "none", "modern_street": "", "modern_number": "",
                           "base_number_used": "", "street_check": "", "notes": "", "side": "", "parcel1832": "", "parcel_certainty": ""}
                    rows.append(row)
                    if not (wijk and re.match(r"\d", number)):
                        row["notes"] = "no wijk address in entry"
                        stats["none"] += 1
                        continue
                    data = lookup(wijk, number, cache)
                    hits = year_hits(data, year)
                    numbers = sorted({r["newNumber"] for r in hits if r.get("newNumber")})
                    streets = sorted({r["street"] for r in hits})
                    if hits:
                        row["status"] = "house" if len(numbers) == 1 else "ambiguous" if numbers else "street_only"
                        row["modern_street"] = " / ".join(streets)
                        row["modern_number"] = " / ".join(numbers)
                        row["base_number_used"] = "y" if data.get("baseNumberUsed") else ""
                        # a house followed over a renumbering carries its later street; the street of the old number is in `before`
                        before = ((data.get("renumbered") or {}).get("before") or {}).get("street")
                        row["street_check"] = "ok" if any(same_street(row["book_street"], s) for s in streets + [before]) else "differs"
                        row["side"] = " / ".join(sorted({r["side"] for r in hits if r.get("side")}))
                    parcel = data.get("parcel1832") or {}
                    if parcel.get("sectie") and parcel.get("perceel"):
                        row["parcel1832"], row["parcel_certainty"] = f'{parcel["sectie"]} {parcel["perceel"]}', parcel.get("certainty") or ""
                    elif quay_parcel(hits):
                        row["parcel1832"], row["parcel_certainty"] = quay_parcel(hits)
                    row["notes"] = ",".join(n for n in data.get("notes", []) if n not in ("city", "snapshot"))
                    if data.get("results") and not hits:
                        row["notes"] += ",known_only_in_other_period"
                    stats[row["status"]] += 1
                    stats["street_" + row["street_check"]] += bool(row["street_check"])
    finally:
        CACHE.write_text(json.dumps(cache, ensure_ascii=False))
    with (OUT / "addresses.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} entries, {len(cache)} unique wijk addresses looked up → {OUT / 'addresses.csv'}")
    print(dict(stats))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--refresh-sides"]
    main(int(args[0]) if args else 1854, "--refresh-sides" in sys.argv)
