#!/usr/bin/env python3
"""
Street register from the scan: cut a page into column strips, have Gemini read
each strip (agy on the homelab), and tie the reading to the OCR word ids of the
page JSON. The result is the page's .tsv for _pipeline/fixes/street_register_page.py.

  strips  <json_dir> <scans_dir> <out_dir> [stem ...]   cut column strips, write out_dir/strips.tsv   (needs Pillow)
  run     <work_dir> [k/n]                              on the homelab: read every strip not read yet (resumable);
                                                        k/n = worker k of n, for runs side by side
  align   <json_dir> <work_dir> <tsv_dir> <db> <streets_1926.csv>
                                                        reading + OCR words -> <tsv_dir>/pagina-NNNN.tsv
  expand  <work_dir>                                    on the homelab: write out the occupations in
                                                        work_dir/occupations.txt -> occupations.tsv (resumable)

work_dir holds strips.tsv, the strip images, and one <strip>.txt per reading.
"""
from __future__ import annotations

import csv
import difflib
import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

MODEL = "gemini-4-hydrogen-low"
HEADER = re.compile(r"GRONINGER|LEMMER|STOOMBOOT|MAATSCHAPPIJ|Dagelijksche|Zaandam|Rotterdam")
NOT_REGISTER = {"0606", "0607", "0649"}  # two advertisement pages and the last page of the name register
FOOTER = re.compile(r"HANDELSDRUKWERK|HANDELSDRUKKERIJ|BILLIJKE|PRIJZEN|TELEFOON")

PROMPT = """Je krijgt een strook uit het Adresboek van Groningen 1926: één kolom van het stratenregister
("Alphabetische lijst der straten, grachten, pleinen, enz., met inwoners"). Lees de kolom van boven naar beneden
en geef elke regel terug in het formaat hieronder. Sla niets over en verzin niets. Schrijf letterlijk wat er
staat, met de afkortingen en de spelling van het boek. Is een teken onleesbaar, schrijf dan je beste lezing.

Soorten regels, één per uitvoerregel, velden gescheiden door een | :

S|straatkop zoals gedrukt
   De vet gedrukte, gecentreerde straatnaam, bv. "A. (Hooge der)" of "Kerklaan". Ook een tussenkop als
   "Noordzijde" of "Oneven nummers" krijgt een eigen S-regel.
L|tekst
   De cursieve regel(s) onder een kop: "Loopt van ... tot ...". Twee gedrukte regels worden één L-regel.
E|huisnummer|voorvoegsel|voorletters|tussenvoegsel|naam|beroep|soort|letterlijk
   Eén bewoner of bedrijf. Een bewoner die over twee of drie gedrukte regels loopt (de vervolgregel springt in of
   staat rechts uitgelijnd) is één E-regel.
   - huisnummer: zoals gedrukt aan het begin van de regel, bv. 12, 12a, 3¹ (hoge cijfers als ¹ ² ³), 5-6, 22-23.
     Leeg als de regel geen eigen nummer heeft (die bewoner woont op het nummer erboven).
   - voorvoegsel: titel vóór de voorletters: Wed., Mej., Mevr., Gez., Dr., Mr., Ds., Prof., Ir., Jhr., Fa., Firma. Anders leeg.
   - voorletters: bv. "J. H." of "Jac." of "Helene J. M.". Leeg bij een bedrijf.
   - tussenvoegsel: v., v. d., de, ten, ter, van 't, enz. Anders leeg.
   - naam: de achternaam zonder tussenvoegsel, zonder de komma erachter. Bij een bedrijf, instelling, pakhuis,
     kantoor, magazijn, school, kerk of ander gebouw: de hele omschrijving zoals gedrukt.
   - beroep: wat na de komma achter de naam staat, zoals gedrukt, met de punt. Leeg als er geen beroep staat.
   - soort: P voor een persoon, O voor een bedrijf, instelling of gebouw.
   - letterlijk: de volledige regel(s) precies zoals gedrukt, vanaf het huisnummer, vervolgregels erachter met
     een spatie; een afbreekstreepje aan het regeleinde laat je staan.
N|huisnummer
   Een huisnummer dat alleen staat, zonder bewoner erachter.
X|tekst
   Al het andere: paginanummer, advertentieregel, titel van het register, een afgesneden stukje van een
   buurkolom.

Voorbeeld:
S|Kerklaan
L|Loopt van Nieuwe Ebbingestraat tot Noorderstationsstraat.
E|1|Wed.|P. B.||Bos||P|1 Wed. P. B. Bos.
E|2||J.||Hofstede|Barbier.|P|2 J. Hofstede, Barbier.
E|||W. A.|v. d.|Hoeven|Magazijnchef.|P|W. A. v. d. Hoeven, Maga- zijnchef.
E|3¹-3²||||Pakhuizen||O|3¹—3² Pakhuizen.
E|13||||N.V. Handelsver. „Atlanta" Puddingfabriek||O|13 N.V. Handelsver. „Atlanta" Pud- dingfabriek.
E|14|Firma|J.||Muller|Lederhandel.|O|14 Firma J. Muller, Lederhandel.
N|14b

Geef alleen deze regels terug, zonder uitleg, zonder codeblok."""


def wid(x) -> str:
    return x if isinstance(x, str) else f"w_{x:04d}"


def layout(page: dict) -> dict:
    """Body words, the three column x ranges and the body's y range, from the OCR words.
    A word carries the left edge of its line and its own right edge."""
    words = page["words"]
    by_line: dict[str, list[dict]] = {}
    for w in words:
        by_line.setdefault(w["line_id"], []).append(w)
    height = page["dimensions"]["height"]
    words_by_id = {w["id"]: w for w in words}
    furniture = set()
    for line in by_line.values():
        text, y = " ".join(w["text"] for w in line), line[0]["bbox"][1]
        # The page number stands alone above the advertisement line; lower down a lone number is a house number.
        if (y < 0.25 * height and HEADER.search(text)) or (y < 0.085 * height and re.fullmatch(r"\d{1,3}", text)) or \
                (y > 0.75 * height and FOOTER.search(text)):
            furniture |= {w["id"] for w in line}
    # What the OCR saw above the page number or below the footer is the edge of the scan.
    tops = [words_by_id[i]["bbox"][1] for i in furniture if words_by_id[i]["bbox"][1] < 0.5 * height]
    bottoms = [words_by_id[i]["bbox"][3] for i in furniture if words_by_id[i]["bbox"][1] > 0.5 * height]
    furniture |= {w["id"] for w in words if (tops and w["bbox"][3] < min(tops)) or (bottoms and w["bbox"][1] > max(bottoms))}
    body = [w for w in words if w["id"] not in furniture]
    # Column left edges: the house numbers are left-aligned, so the starts of lines that open with a number
    # pile up there. Lines the OCR ran across a gutter only thin the pile of the right-hand column.
    width = page["dimensions"]["width"]
    lines = [line for line in by_line.values() if line[0]["id"] not in furniture]
    starts = sorted(min(w["bbox"][0] for w in line) for line in lines)
    numbered = sorted(min(w["bbox"][0] for w in line) for line in lines if line[0]["text"][:1].isdigit())
    ends = sorted(w["bbox"][2] for w in body)
    left, right = starts[len(starts) // 50], min(width, ends[-max(1, len(ends) // 200)] + 40)
    span = right - left

    def edge(lo: float, hi: float) -> int:
        """The leftmost 12 px window between lo and hi where many numbered lines start."""
        for pool in (numbered, starts):
            cand = [x for x in pool if left + lo * span <= x <= left + hi * span]
            if len(cand) >= 3:
                break
        pile = {x: sum(1 for y in cand if 0 <= y - x < 12) for x in cand}
        return min((x for x in pile if pile[x] >= 0.4 * max(pile.values())), default=int(left + lo * span))

    cuts = [edge(0.25, 0.48), edge(0.58, 0.82)]
    cols = [(max(0, left - 15), cuts[0]), (cuts[0], cuts[1]), (cuts[1], right)]
    return {"body": body, "furniture": furniture, "cols": cols, "y": (max(0, min(w["bbox"][1] for w in body) - 12),
                                             min(height, max(w["bbox"][3] for w in body) + 12))}


def strips(json_dir: str, scans_dir: str, out_dir: str, *stems: str) -> None:
    from PIL import Image
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for path in sorted(Path(json_dir).glob("*.json")):
        if path.stem[-4:] in NOT_REGISTER or (stems and path.stem[-4:] not in stems):
            continue
        lay = layout(json.loads(path.read_text(encoding="utf-8")))
        img = Image.open(Path(scans_dir) / f"{path.stem}.jpg")
        y0, y1 = lay["y"]
        cuts = []
        for edge in (lay["cols"][1][0], lay["cols"][2][0]):
            # The gutter is the cleanest 4 px band just left of the numbers; a wide number ("20-20a") starts in it.
            band = img.crop((edge - 45, y0, edge + 3, y1)).convert("L").point(lambda v: 255 * (v < 110))
            ink = list(band.resize((band.width, 1), Image.BOX).tobytes())
            clean = [v <= min(ink) + 1 for v in ink] + [False]
            runs, start = [], None
            for i, ok in enumerate(clean):  # the widest clean run; its middle is the cut
                if ok and start is None:
                    start = i
                elif not ok and start is not None:
                    runs.append((i - start, start))
                    start = None
            n, start = max(runs)
            cuts.append(edge - 45 + start + n // 2)
        cols = [(lay["cols"][0][0], cuts[0]), (cuts[0], cuts[1]), (cuts[1], lay["cols"][2][1])]
        for c, (x0, x1) in enumerate(cols, 1):
            name = f"{path.stem[-4:]}-{c}.jpg"
            img.crop((x0, y0, x1, y1)).save(out / name, quality=92)
            rows.append(f"{name}\t{x0}\t{x1}\t{y0}\t{y1}")
    (out / "strips.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"{len(rows)} strips in {out}")


def agy(image: Path) -> str:
    """One headless agy turn in an empty directory (the cwd is the agent's workspace). As transcribe-bench."""
    with tempfile.TemporaryDirectory(prefix="sr_agy_") as tmp:
        scan = Path(tmp) / image.name
        scan.write_bytes(image.read_bytes())
        prompt = (f"{PROMPT}\n\nDe afbeelding staat op dit pad, lees hem eerst:\n{scan}\n"
                  "Gebruik alleen read_file voor deze afbeelding; voer geen commando's of scripts uit.")
        proc = subprocess.run(["agy", "--model", MODEL, "--output-format", "stream-json", "--print-timeout", "15m",
                               "-p", prompt], capture_output=True, text=True, timeout=1000, cwd=tmp)
    events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    init = next((e["init"] for e in events if e.get("event") == "init"), {})
    result = next((e["result"] for e in events if e.get("event") == "result"), None) or {}
    if init.get("model") != MODEL:
        raise RuntimeError(f"agy ran {init.get('model')!r}: {proc.stderr[-300:]}")
    if result.get("status") != "SUCCESS":
        raise RuntimeError(f"agy: {str(result.get('error') or proc.stderr)[-300:]}")
    return result.get("response") or ""


def run(work_dir: str, part: str = "0/1") -> None:
    work = Path(work_dir)
    k, n = map(int, part.split("/"))
    todo = [work / line.split("\t")[0] for line in (work / "strips.tsv").read_text().splitlines()][k::n]
    todo = [p for p in todo if not p.with_suffix(".txt").exists()]
    print(f"{len(todo)} strips to read", flush=True)
    for i, image in enumerate(todo, 1):
        errors = empty = 0
        while not image.with_suffix(".txt").exists():
            try:
                text = agy(image)
            except Exception as e:  # quota or network: the 5-hour limit comes back by itself, so wait
                errors += 1
                print(f"{image.name}: {e}", flush=True)
                if errors > 36:
                    sys.exit("6 hours of errors: stopping. Run again to resume.")
                time.sleep(600)
                continue
            if text.count("\nE|") > 3 or text.count("\n") > 10:
                image.with_suffix(".txt").write_text(text, encoding="utf-8")
                print(f"[{i}/{len(todo)}] {image.name}: {text.count(chr(10)) + 1} rows", flush=True)
            else:  # an empty answer with status SUCCESS is transient
                empty += 1
                if empty >= 3:
                    print(f"[{i}/{len(todo)}] {image.name}: FAILED, 3 empty answers", flush=True)
                    break
    print("done", flush=True)


SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")
DASH = re.compile(r"\s*[—–-]+\s*")


def chars(text: str) -> str:
    """What two readings of one line share: letters and digits, lowercase, no accents."""
    text = unicodedata.normalize("NFKD", text.translate(SUPER))
    return "".join(c.lower() for c in text if c.isalnum())


def unbreak(text: str) -> str:
    """"Mineraal- waterfabr." -> "Mineraalwaterfabr."; "Import- Maatschappij" and "Heeren- en" keep the hyphen."""
    text = re.sub(r"(\w)- (?!en |of )(?=[a-zà-ÿ])", r"\1", text)
    return re.sub(r"(\w)- (?=[A-Z])", r"\1-", text).strip()


def no_stop(name: str) -> str:
    """The period that ends the line is not part of a name; that of "Jaczn." or "& Co." is."""
    return re.sub(r"(?<![.\s])(?<!zn)(?<!Jr)(?<!Sr)(?<!Co)(?<!Cie)(?<!Mij)(?<!Gebr)\.$", "", name)


def reading(path: Path) -> list[dict]:
    """The rows of one strip reading. Every row gets its literal text and, for an entry, its fields."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, _, rest = line.strip().partition("|")
        if kind not in ("S", "L", "E", "N", "X") or not rest.strip():
            continue
        row = {"kind": kind, "text": rest.strip()}
        if kind == "E":
            # Read from the right: the model now and then drops or doubles an empty field at the left.
            f = [x.strip() for x in rest.split("|")]
            if len(f) < 7 or f[-2].upper() not in ("P", "O") or chars(f[-4]) not in chars(f[-1]):
                row["kind"] = "U"  # cannot be trusted field by field: someone must look
            else:
                row.update(number=DASH.sub("-", f[0]), prefix=f[-7] if len(f) > 7 else "",
                           initials=" ".join(x for x in (f[-6], f[-5]) if x),
                           name=no_stop(unbreak(f[-4])),
                           occupation=unbreak(f[-3]), org=f[-2].upper() == "O", text=f[-1])
        rows.append(row)
    return rows


def column_words(page: dict, cols: list[tuple[int, int]], skip: set[str]) -> list[list[tuple[dict, int]]]:
    """Per column the OCR words in reading order, each with the number of its printed line.
    On most pages a word carries the left edge of its OCR line and its own right edge; it then starts
    where the word before it ends. The middle of the word places it in a column."""
    segs: dict[tuple[str, int], list[dict]] = {}
    last: dict[str, dict] = {}
    for w in page["words"]:
        prev, last[w["line_id"]] = last.get(w["line_id"]), w
        if w["id"] in skip:
            continue
        x0 = prev["bbox"][2] if prev and prev["bbox"][0] == w["bbox"][0] else w["bbox"][0]
        mid = (max(x0, w["bbox"][2] - 250) + w["bbox"][2]) / 2
        c = next((i for i, (lo, hi) in enumerate(cols) if mid < hi), len(cols) - 1)
        segs.setdefault((w["line_id"], c), []).append(w)
    out = []
    for c in range(len(cols)):
        mine = sorted((sum(w["bbox"][1] + w["bbox"][3] for w in ws) / 2 / len(ws), min(w["bbox"][2] for w in ws), ws)
                      for (_, col), ws in segs.items() if col == c)
        words, line, last_y = [], -1, -99.0
        i = 0
        while i < len(mine):  # segments at one height are one printed line, left to right
            j = i
            while j < len(mine) and mine[j][0] - mine[i][0] < 7:
                j += 1
            line += 1
            for _, _, ws in sorted(mine[i:j], key=lambda m: m[1]):
                words += [(w, line) for w in ws]
            i = j
        out.append(words)
    return out


def tie(words: list[tuple[dict, int]], rows: list[dict]) -> tuple[list[int | None], list[bool]]:
    """For every OCR word the reading row it belongs to, and whether it spells that row's house number:
    align the two texts letter by letter."""
    a, a_word = "", []
    for i, (w, _) in enumerate(words):
        t = chars(w["text"])
        a, a_word = a + t, a_word + [i] * len(t)
    b, b_row, b_num = "", [], []
    for i, r in enumerate(rows):
        t = chars(r["text"])
        r["n_chars"], r["hit"] = len(t), 0
        lead = len(chars(r.get("number", ""))) if t.startswith(chars(r.get("number", ""))) else 0
        b, b_row, b_num = b + t, b_row + [i] * len(t), b_num + [k < lead for k in range(len(t))]
    votes, in_number = [dict() for _ in words], [0] * len(words)
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            v = votes[a_word[blk.a + k]]
            v[b_row[blk.b + k]] = v.get(b_row[blk.b + k], 0) + 1
            rows[b_row[blk.b + k]]["hit"] += 1
            in_number[a_word[blk.a + k]] += 1 if b_num[blk.b + k] else -1
    got = [max(v, key=v.get) if v else None for v in votes]
    # A printed line of which the reading has under 40% is a line the model skipped: its words stay loose,
    # whatever stray letters matched. Elsewhere a word the reading spells differently goes with its line.
    seen, size = {}, {}
    for (w, line), v in zip(words, votes):
        seen[line] = seen.get(line, 0) + sum(v.values())
        size[line] = size.get(line, 0) + len(chars(w["text"]))
    for i, (w, line) in enumerate(words):
        if seen[line] < 0.4 * size[line]:
            got[i] = None
        elif got[i] is None:
            near = sorted((abs(j - i), j) for j in range(len(words)) if words[j][1] == line and votes[j])
            got[i] = max(votes[near[0][1]], key=votes[near[0][1]].get) if near else None
    return got, [n > 0 for n in in_number]


def place(columns: list[list]) -> None:
    """Second pass over a page's columns ([words, rows, got, ...] each, got from tie): give every row its
    "extra" words. Shared with occupation_register_scan.py."""
    # Where the OCR ran two printed lines together its words come in the wrong order and stay loose.
    # Such a word goes to the row, in any column, that still lacks exactly that word; nearest in height wins.
    lacking, misfit = [], set()
    near = lambda t, cw: t == cw or len(cw) > 3 and difflib.SequenceMatcher(None, t, cw).ratio() >= 0.75
    for c, (words, rows, got, _) in enumerate(columns):
        y = 0.0
        for i, r in enumerate(rows):
            if r["kind"] == "E" and r["hit"] < 0.6 * r["n_chars"]:  # mostly another row's words: let them go
                got[:] = [None if g == i else g for g in got]
            mine = [k for k, g in enumerate(got) if g == i]
            want = [chars(t) for t in r["text"].split()]
            odd = []
            for k in mine:
                cw = chars(words[k][0]["text"])
                want.remove(cw) if cw in want else odd.append((k, cw))
            # A word its row does not spell, not even nearly, may be another row's (OCR lines run together).
            misfit |= {(c, k) for k, cw in odd if cw and not any(near(t, cw) for t in want)}
            y = sum(words[k][0]["bbox"][1] for k in mine) / len(mine) if mine else y + 17  # no words: a line on
            r["extra"], r["y"] = [], y
            lacking += [(t, c, i) for t in want if t]
    for c, (words, rows, got, _) in enumerate(columns):
        for k, ((w, _), g) in enumerate(zip(words, got)):
            cw = chars(w["text"])
            # Goes to the row that lacks this word (or nearly this word); a single letter only on its own line.
            cand = [(t != cw, dy, n) for n, (t, c2, i) in enumerate(lacking)
                    if cw and (g is None or (c, k) in misfit and (c2, i) != (c, g)) and near(t, cw)
                    and (dy := abs(columns[c2][1][i]["y"] - w["bbox"][1])) < (80 if len(cw) > 1 else 15)]
            if cand:
                _, c2, i = lacking.pop(min(cand)[2])
                columns[c2][1][i]["extra"].append(w)
                got[k] = -1  # placed in another row


SIDE = re.compile(r"\s*\(?\b[NZOW]\.\s?Z\.?\)?\s*$")


# Headings the reviewed street list does not have (or has in an OCR spelling), named as their neighbours are there.
HEADINGS = {
    "Brouwersgang (Schuitend. O.Z.)": "Schuitend. O.Z. Brouwersgang",
    "H. L. Wichersstraat (Verlengde)": "Verlengde H.L. Wichersstraat",
    "Petersstraat (C. H.)": "C.H. Petersstraat",
    "Snikkevaardersgang (Binnen Damsterdiep)": "Snikkevaardersgang",
    "Verversgang (Schuitendiep)": "Verversgang",
}


def street_namer(db_path: str, csv_path: str):
    """heading as printed -> the name the rest of the book files the street under (the BAG name where one exists).
    Order: the reviewed street list, what the DB's entries under this heading mostly have, the pipeline's normaliser."""
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
    from normalize_streets import normalize_street_text
    from build_db import corrected_street_name
    key = lambda t: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", t).lower())
    listed: dict[str, dict] = {}
    for row in csv.DictReader(open(csv_path, encoding="utf-8")):
        if row["review"] == "Y":
            listed.setdefault(key(row["printed_heading"]), row)
            listed.setdefault(key(SIDE.sub("", row["printed_heading"])), row)
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

    def name(heading: str) -> tuple[str, str]:
        if heading in HEADINGS:
            return HEADINGS[heading], "script"
        row = listed.get(key(heading)) or listed.get(key(SIDE.sub("", heading)))
        # A lowercase bag_name is a later rename (Lissabonsteeg -> lissabonstraat): the book keeps its own name,
        # match_addresses.HISTORICAL_RENAMES finds the pand.
        if row and row["bag_name"] and row["bag_name"] != row["bag_name"].lower():
            return row["bag_name"], "list"
        most = db.execute("SELECT address_street_expanded, count(*) FROM entries WHERE rtrim(address_street, '.') = ? "
                          "AND address_street_expanded IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 1",
                          (heading,)).fetchone()
        if most and most[1] >= 3:
            return most[0], "db"
        if row:
            return row["name_1926"], "list"
        return corrected_street_name(normalize_street_text(heading) or heading) or heading, "normaliser"

    return name


def ids(words: list[dict]) -> str:
    """w_0015, w_0016, w_0018 -> "15-16,18"."""
    nums, out = sorted(int(w["id"][2:]) for w in words), []
    for n in nums:
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def align(json_dir: str, work_dir: str, tsv_dir: str, db_path: str, csv_path: str) -> None:
    """Write <tsv_dir>/pagina-NNNN.tsv for every page whose three strips are read, and print what did not fit."""
    work, out, namer = Path(work_dir), Path(tsv_dir), street_namer(db_path, csv_path)
    guessed = {}
    out.mkdir(parents=True, exist_ok=True)
    geometry = {}
    for line in (work / "strips.tsv").read_text().splitlines():
        name, x0, x1, *_ = line.split("\t")
        geometry.setdefault(name[:4], {})[int(name[5])] = (int(x0), int(x1))
    street, number = ["", "", ""], ""  # the street and house number a page inherits from the page before it
    for stem in sorted(geometry):
        texts = [work / f"{stem}-{c}.txt" for c in (1, 2, 3)]
        if not all(t.exists() for t in texts):
            street, number = ["?", "?", ""], ""
            continue
        page = json.loads(next(Path(json_dir).glob(f"*_{stem}.json")).read_text(encoding="utf-8"))
        cols = [geometry[stem][c] for c in (1, 2, 3)]
        furniture = layout(page)["furniture"]
        lines = [f"# Page {stem} (printed p. {page.get('page_number')}), read from the scan by {MODEL} and tied to the "
                 "OCR words by street_register_scan.py.",
                 "# !  columns: x ranges on the scan that clamp the boxes",
                 "# @  column (1-3)",
                 "# S  heading word ids \t heading as printed \t street_expanded \t street to borrow a street-level point from",
                 "# E  number word ids \t text word ids \t number \t initials \t name \t occupation \t "
                 "occupation_expanded (empty = glossary) \t org \t name_prefix \t old entry numbers whose hand edits "
                 "this row takes over",
                 "# D  old entry numbers \t why no row takes over their hand edits",
                 "# L  word ids \t the 'Loopt van ... tot ...' line under a heading",
                 "# N  word ids \t a house number printed without a resident",
                 "# X  word ids \t page header, footer, advertisement, OCR noise",
                 "!\tcolumns\t" + ",".join(f"{a}-{b}" for a, b in cols)]
        lines.append(f"X\t{ids([w for w in page['words'] if w['id'] in furniture])}\tpage number, header, footer")
        if street[0] == "?":
            lines.append("U\t\tthe page before this one is not read yet: the street it continues is unknown")
        if street[0]:
            lines.append(f"S\t\t{street[0]}\t{street[1]}")
        stats = {"entries": 0, "unread": [], "no_words": 0, "weak": 0, "bad": 0, "numbers": []}
        columns = []
        for words, text in zip(column_words(page, cols, furniture), texts):
            rows = reading(text)
            got, is_number = tie(words, rows)
            columns.append([words, rows, got, is_number])
        place(columns)
        for c, (words, rows, got, is_number) in enumerate(columns, 1):
            lines.append(f"@\t{c}")
            loose = [w for (w, _), g in zip(words, got) if g is None]
            if loose:  # OCR words the reading has no row for
                noise = [w for w in loose if len(re.sub(r"[^a-z0-9]", "", chars(w["text"]))) < 3]
                real = [w for w in loose if w not in noise]
                if noise:
                    lines.append(f"X\t{ids(noise)}\t" + " ".join(w["text"] for w in noise))
                if real:
                    lines.append(f"U\t{ids(real)}\t" + " ".join(w["text"] for w in real))
                    stats["unread"] += [w["text"] for w in real]
            for i, r in enumerate(rows):
                mine = [w for (w, _), g in zip(words, got) if g == i] + r["extra"]
                if r["kind"] == "U":
                    stats["bad"] += 1
                    lines.append(f"U\t{ids(mine)}\t{r['text']}")
                    continue
                if r["kind"] == "S":
                    heading = r["text"].rstrip(". ")
                    street = [heading, *namer(heading)]
                    if street[2] == "normaliser":
                        guessed[heading] = (street[1], stem)
                    number = ""
                    lines.append(f"S\t{ids(mine)}\t{heading}\t{street[1]}")
                elif r["kind"] in ("L", "N", "X"):
                    if mine:
                        lines.append(f"{r['kind']}\t{ids(mine)}\t{r['text']}")
                else:
                    stats["entries"] += 1
                    stats["no_words"] += not mine
                    have = sum(len(chars(w["text"])) for w in mine)
                    stats["weak"] += bool(mine) and not 0.6 * r["n_chars"] <= have <= 1.5 * r["n_chars"]
                    if not 0.6 * r["n_chars"] <= have <= 1.5 * r["n_chars"]:  # for a look at the scan
                        print(f"  check {stem} col {c}: {r['text']}  <-  {' '.join(w['text'] for w in mine) or '(no words)'}")
                    num = [w for (w, _), g, n in zip(words, got, is_number) if g == i and n]
                    if not num and r["number"]:  # a short number the alignment matched elsewhere
                        num = [w for w in mine if chars(w["text"]) == chars(r["number"])][:1]
                    if num and chars("".join(w["text"] for w in num)) != chars(r["number"]):
                        stats["numbers"].append(f"{r['number']}~{' '.join(w['text'] for w in num)}")
                    number = r["number"].rstrip(".") or number
                    lines.append("\t".join(["E", ids(num), ids([w for w in mine if w not in num]), number,
                                            r["initials"], r["name"], r["occupation"], "",
                                            "org" if r["org"] else "", r["prefix"]]))
        (out / f"pagina-{stem}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        if True:
            print(f"{stem}: {stats['entries']} entries, {stats['no_words']} without OCR words, {stats['weak']} weak, "
                  f"{stats['bad']} bad rows, unread {len(stats['unread'])} {stats['unread'][:12]}, "
                  f"numbers {stats['numbers'][:12]}")
    print("headings named by the normaliser only (check them):")
    for heading, (name, stem) in sorted(guessed.items()):
        print(f"  {stem}\t{heading}\t{name}")


def expand(work_dir: str) -> None:
    """Write out occupation abbreviations, 150 per agy turn. Resumable: a chunk whose answer exists is skipped."""
    work = Path(work_dir)
    todo = [x for x in (work / "occupations.txt").read_text(encoding="utf-8").splitlines() if x.strip()]
    for n in range(0, len(todo), 150):
        part = work / f"occupations-{n:05d}.tsv"
        if part.exists():
            continue
        chunk = todo[n:n + 150]
        prompt = ("Hieronder staan beroepen en bedrijfsomschrijvingen uit het Adresboek van Groningen 1926, afgekort "
                  "zoals gedrukt, één per regel. Schrijf elke regel voluit in de spelling van 1926 (bv. Pakhuiskn. = "
                  "Pakhuisknecht, Agent v. Pol. = Agent van Politie, Mach. S.S. = Machinist Staatsspoorwegen, "
                  "Koopm. = Koopman, Onderw. = Onderwijzer, Leer. M.O. = Leeraar Middelbaar Onderwijs, Ambt. = "
                  "Ambtenaar, Wed. = Weduwe). Wat al voluit staat blijft gelijk. Verander niets aan de betekenis en "
                  "voeg niets toe; geen punt aan het eind. Antwoord met precies evenveel regels, elk als: "
                  "afkorting<TAB>voluit. Geen uitleg, geen codeblok.\n\n" + "\n".join(chunk))
        with tempfile.TemporaryDirectory(prefix="sr_agy_") as tmp:
            proc = subprocess.run(["agy", "--model", MODEL, "--output-format", "stream-json", "--print-timeout", "15m",
                                   "-p", prompt], capture_output=True, text=True, timeout=1000, cwd=tmp)
        events = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
        text = next((e["result"].get("response") or "" for e in events if e.get("event") == "result"), "")
        pairs = [line.split("\t") for line in text.splitlines() if "\t" in line]
        got = {a.strip(): b.strip() for a, b, *_ in pairs}
        missing = [c for c in chunk if c not in got]
        print(f"chunk {n}: {len(got)} of {len(chunk)} written out, missing {missing[:5]}", flush=True)
        if len(missing) < 15:  # the few it skipped stay as printed
            part.write_text("".join(f"{c}\t{got[c]}\n" for c in chunk if c in got), encoding="utf-8")
    parts = sorted(work.glob("occupations-*.tsv"))
    (work / "occupations.tsv").write_text("".join(p.read_text(encoding="utf-8") for p in parts), encoding="utf-8")


if __name__ == "__main__":
    cmd = {"strips": strips, "run": run, "align": align, "expand": expand}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not cmd:
        sys.exit(__doc__)
    cmd(*sys.argv[2:])
