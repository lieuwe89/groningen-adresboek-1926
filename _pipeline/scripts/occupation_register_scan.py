#!/usr/bin/env python3
"""
Occupation register ("Lijst van beroepen, bedrijven, enz.", scans 0804-0836) from the scan: cut a page
into its four column strips, have Gemini read each strip (agy on the homelab), and tie the reading to the
OCR word ids of the page JSON. The result is the page's .tsv for _pipeline/fixes/occupation_register_page.py.
The street register's version of this is street_register_scan.py; the reading, tying and agy code is its.

  strips  <json_dir> <scans_dir> <out_dir>      cut column strips and OCR each one, write out_dir/strips.tsv
                                                (needs Pillow and tesseract with nld; TESSDATA_PREFIX says where)
  run     <work_dir> [k/n]                      on the homelab: read every strip not read yet (resumable)
  align   <json_dir> <work_dir> <tsv_dir>       reading + OCR words -> <tsv_dir>/pagina-NNNN.tsv and .words.json.gz

The page's own OCR words are not used: Tesseract read all four columns at once and ran lines of neighbouring
columns together (0811: half the page in lines 100 px high, the word boxes spread evenly over them), and the left
edge of a line is up to 40 px off. One column at a time it reads every line. The new words replace the page's
words, except the page number, running head and footer.

Why: the first extraction read the running head ("Dagelijksche dienst op Sneek, ...") and surnames as
occupation headings and repeated entries (NEXT_STEPS.md, section 21).
"""
from __future__ import annotations

import csv
import gzip
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

import street_register_scan as srs
from street_register_scan import MODEL, chars, column_words, ids, layout, no_stop, place, tie, unbreak

SCANS = range(804, 837)  # 0802-0803 are street register, 0837-0838 advertisements
COLUMNS = 4

srs.PROMPT = PROMPT = """Je krijgt een strook uit het Adresboek van Groningen 1926: één kolom van de "Lijst van beroepen,
bedrijven, enz.". Onder elke vet gedrukte, gecentreerde beroepskop staan de beoefenaars, één per regel, als
"Achternaam (voorletters)". Lees de kolom van boven naar beneden en geef elke regel terug in het formaat
hieronder. Sla niets over en verzin niets. Schrijf letterlijk wat er staat, met de afkortingen en de spelling
van het boek. Is een teken onleesbaar, schrijf dan je beste lezing.

Soorten regels, één per uitvoerregel, velden gescheiden door een | :

K|kop zoals gedrukt|kop voluit
   Een vet gedrukte, gecentreerde beroepskop, bv. "Aannemers." of "Brandstoffen. (In)". Een kop over twee of
   drie gedrukte regels ("Café-Rest., Koffiehuizen" / "en Logementen.") is één K-regel. Kop voluit: dezelfde
   kop met de afkortingen uitgeschreven en zonder punt aan het eind, bv. "Café-Restaurants, Koffiehuizen en
   Logementen"; staat er niets afgekort, dan dezelfde tekst zonder punt.
A|letter
   De grote losse letter die een nieuwe letter van het alfabet aankondigt, bv. "A." of "C."
E|naam|voorvoegsel|voorletters|tussenvoegsel|toevoeging|soort|letterlijk
   Eén beoefenaar. Een beoefenaar die over twee of drie gedrukte regels loopt (de vervolgregel springt in of
   staat rechts uitgelijnd) is één E-regel.
   - naam: wat vóór het haakje staat, zoals gedrukt: "Bakker", "Jansen Bzn.", "Bol & Zn", "Kruizinga Jr.".
     Bij een bedrijf zonder persoon tussen haakjes de hele naam: "Coöp. Bouwondern. (Gron.)",
     "Broodfabriek „Hunze"", "Geersinga en Postema".
   - voorvoegsel: titel of firma-aanduiding tussen de haakjes: Wed., Mej., Mevr., Gez., Gebr., Erven, Dr., Mr.,
     Fa., fa., Firma, N.V., N.V. v/h Fa. Anders leeg.
   - voorletters: bv. "J. H." of "Joh." of "Eiko". Leeg als er geen staan.
   - tussenvoegsel: v., v. d., van, de, ter, van der, enz. zoals het tussen de haakjes staat. Anders leeg.
   - toevoeging: een tweede stel haakjes of een aanhangsel, bv. "firma L. A. Brink", "en gros", "v/h. L. Meijer".
     Anders leeg.
   - soort: P voor een persoon (ook een firma op iemands naam, zoals "Koster & Zn. (fa. H.)"), O voor een
     bedrijf of instelling zonder persoonsnaam.
   - letterlijk: de volledige regel(s) precies zoals gedrukt, vervolgregels erachter met een spatie; een
     afbreekstreepje aan het regeleinde laat je staan.
Z|tekst
   Een verwijzing onder of achter een kop, bv. "(Zie Koffie en Thee.)". Staat ze op dezelfde regel als de kop
   ("Confiseurs. (Zie Koek- en Banketbakkers)"), geef dan eerst de K-regel met alleen de kop en daarna de Z-regel.
X|tekst
   Al het andere: paginanummer, de regels boven de pagina ("GRONINGER LEMMER STOOMBOOT MAATSCHAPPIJ.",
   "Dagelijksche dienst op Sneek, ..."), de regel onder de pagina, de titel van de lijst, een advertentie
   (alle tekst van één advertentie op één X-regel), een afgesneden stukje van een buurkolom.

Voorbeeld:
X|Dagelijksche dienst op
K|Aardappelen engros. (Kooplieden in)|Aardappelen engros (Kooplieden in)
E|Adema & Post|Fa.||||O|Adema & Post (Fa.)
E|Berg Jr.||A.|v. d.||P|Berg Jr. (A. v. d.)
E|Huitsingh Siccama||H. H.|||P|Huitsingh Siccama (H. H.)
E|Boer|Wed.|J. W.|de||P|Boer (Wed. J. W. de)
E|Timmer||Joh.||firma L. A. Brink|P|Timmer (Joh.) (firma L. A. Brink)
E|Graaf||J.|de|engros|P|Graaf (J. de) engros
E|Coöp. Bouwondern. (Gron.)||||||O|Coöp. Bouwondern. (Gron.)
A|B.
K|Bakkers.|Bakkers
Z|(Zie Broodbakkers.)
K|Confiseurs.|Confiseurs
Z|(Zie Koek- en Banketbakkers)

Geef alleen deze regels terug, zonder uitleg, zonder codeblok."""


def gutters(img, lay: dict) -> tuple[list[int], float, float]:
    """The three cuts between the columns at mid height, and the page's skew (px of x per px of y): the scans
    lean up to 1 degree, 35 px over a page, as wide as the gutter itself."""
    from PIL import Image
    y0, y1 = lay["y"]
    xs, xe = sorted(w["bbox"][0] for w in lay["body"]), sorted(w["bbox"][2] for w in lay["body"])
    left, right = xs[len(xs) // 50], xe[-max(1, len(xe) // 200)]
    grey = img.convert("L")
    hist, total, seen, tone = grey.crop((left, y0, right, y1)).histogram(), 0, 0, {}
    total = sum(hist)
    for v, n in enumerate(hist):  # ink is the darkest 3%, paper the median; 0831 is a pale, enlarged scan
        seen += n
        for q in (0.03, 0.5):
            if seen >= q * total:
                tone.setdefault(q, v)
    ink_img = grey.point(lambda v: 255 * (v < (tone[0.03] + tone[0.5]) / 2))
    bands, ym = 8, (y0 + y1) / 2
    points: list[list[tuple[float, int]]] = [[], [], []]  # per gutter: (band middle, where the next column starts)
    for band in range(bands):
        b0, b1 = y0 + (y1 - y0) * band // bands, y0 + (y1 - y0) * (band + 1) // bands
        for g in range(COLUMNS - 1):
            c = int(left + (g + 1) / COLUMNS * (right - left))
            strip = ink_img.crop((c - 90, b0, c + 90, b1))
            ink = list(strip.resize((strip.width, 1), Image.BOX).tobytes())
            clean = [v <= min(ink) + 1 for v in ink] + [False]
            runs, start = [], None
            for i, ok in enumerate(clean):
                if ok and start is None:
                    start = i
                elif not ok and start is not None:
                    runs.append((i - start, start))
                    start = None
            n, start = max(runs)
            # The right end of the widest clean run: the lines of a column all start at its left edge, while
            # they end anywhere. Under 12 px is no gutter (an advertisement), the window's end is no edge.
            if n >= 12 and start + n < len(ink):
                points[g].append(((b0 + b1) / 2, c - 90 + start + n))
    slopes = [(x2 - x1) / (ya - yb) for pts in points for (ya, x2) in pts for (yb, x1) in pts if ya - yb > (y1 - y0) / 4]
    skew = statistics.median(slopes) if len(slopes) >= 3 else 0.0
    cuts = [statistics.median(x - skew * (y - ym) for y, x in pts) - 10 if len(pts) >= 2 else None for pts in points]
    known = [(g, c) for g, c in enumerate(cuts) if c is not None]
    if not known:
        raise SystemExit("no gutter found")
    pitch = statistics.median([(c2 - c1) / (g2 - g1) for (g1, c1), (g2, c2) in zip(known, known[1:])] or [(right - left + 25) / COLUMNS])
    g0, c0 = known[0]
    return [round(c if c is not None else c0 + (g - g0) * pitch) for g, c in enumerate(cuts)], skew, ym


def strips(json_dir: str, scans_dir: str, out_dir: str) -> None:
    from PIL import Image, ImageOps
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for n in SCANS:
        path = next(Path(json_dir).glob(f"*_{n:04d}.json"))
        page = json.loads(path.read_text(encoding="utf-8"))
        lay = layout(page)
        img = Image.open(Path(scans_dir) / f"{path.stem}.jpg")
        size = (page["dimensions"]["width"], page["dimensions"]["height"])
        if img.size != size:  # 0831 is a 522 px scan; the OCR and the boxes are on the enlarged page
            img = img.resize(size, Image.LANCZOS)
        cuts, skew, ym = gutters(img, lay)
        # Shear the page upright around mid height: a straight cut then stays in the gutter from top to bottom.
        img = img.transform(img.size, Image.AFFINE, (1, skew, -skew * ym, 0, 1, 0), Image.BICUBIC, fillcolor="white")
        y0, y1 = lay["y"]
        xs = sorted(w["bbox"][0] - skew * (w["bbox"][1] - ym) for w in lay["body"])
        xe = sorted(w["bbox"][2] - skew * (w["bbox"][1] - ym) for w in lay["body"])
        # The last column is as wide as the one before it, or wider when its words say so.
        edges = [max(0, int(xs[len(xs) // 50]) - 20), *cuts,
                 min(size[0], max(int(xe[-max(1, len(xe) // 200)]) + 30, 2 * cuts[-1] - cuts[-2] + 15))]
        for c in range(COLUMNS):
            name = f"{n:04d}-{c + 1}.jpg"
            strip = img.crop((edges[c], y0, edges[c + 1], y1))
            strip.save(out / name, quality=92)
            # psm 6: one block of text. Writes <strip>.tsv with a box per word. In grey with the contrast
            # stretched Tesseract loses fewer lines (0820, column 1: 63 of 63 for 60).
            ImageOps.autocontrast(strip.convert("L"), cutoff=1).save(out / "ocr.png")
            subprocess.run(["tesseract", str(out / "ocr.png"), str(out / name[:-4]), "-l", "nld", "--psm", "6",
                            "-c", "tessedit_create_tsv=1"], check=True, capture_output=True)
            rows.append(f"{name}\t{edges[c]}\t{edges[c + 1]}\t{y0}\t{y1}\t{skew:.5f}\t{ym:.0f}")
    (out / "ocr.png").unlink()
    (out / "strips.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"{len(rows)} strips in {out}")


def reading(path: Path) -> list[dict]:
    """The rows of one strip reading. Kinds as in the .tsv: H heading, A letter, E entry, Z reference, X other,
    U a row that cannot be trusted field by field."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, _, rest = line.strip().partition("|")
        f = [x.strip() for x in rest.split("|")]
        if kind not in ("K", "A", "E", "Z", "X") or not rest.strip():
            continue
        if kind == "K":
            printed = unbreak(f[0])
            rows.append({"kind": "H", "text": printed, "printed": printed.rstrip(". "),
                         "expanded": (f[1] if len(f) > 1 and f[1] else printed).rstrip(". ")})
        elif kind == "E":
            # Read from the right: the model now and then drops or doubles an empty field at the left.
            if len(f) < 7 or f[-2].upper() not in ("P", "O") or chars(f[0]) not in chars(f[-1]):
                rows.append({"kind": "U", "text": f[-1]})
            else:
                rows.append({"kind": "E", "text": f[-1], "name": no_stop(unbreak(f[0])), "prefix": f[-6],
                             "initials": " ".join(x for x in (f[-5], f[-4]) if x), "notes": f[-3],
                             "org": f[-2].upper() == "O"})
        else:
            rows.append({"kind": kind, "text": rest.strip()})
    return rows


def strip_words(page: dict, work: Path, stem: str, geo: dict, furniture: set[str]) -> list[dict]:
    """The page's words anew: its furniture as it was, then the words Tesseract read on each column strip, moved
    back to their place on the leaning page. New ids and line ids go on after the old ones, so that an id never
    means two words."""
    words = [w for w in page["words"] if w["id"] in furniture]
    n = max(int(w["id"][2:]) for w in page["words"])
    line = max(int(w["line_id"].rsplit("_", 1)[1]) for w in page["words"])
    seen = None
    for c, (x0, _) in enumerate(geo["cols"], 1):
        with open(work / f"{stem}-{c}.tsv", encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
                if r["level"] != "5" or not chars(r["text"]) and len(r["text"]) < 2:  # a speck read as a mark
                    continue
                at = (c, r["block_num"], r["par_num"], r["line_num"])
                line, seen = line + (at != seen), at
                left, top, w, h = (int(r[k]) for k in ("left", "top", "width", "height"))
                top += geo["y0"]
                left += x0 + round(geo["skew"] * (top + h / 2 - geo["ym"]))
                n += 1
                words.append({"id": f"w_{n:04d}", "text": r["text"], "bbox": [left, top, left + w, top + h],
                              "conf": round(float(r["conf"])), "line_id": f"line_{line:04d}"})
    return words


def fill(words: list[tuple[dict, int]], rows: list[dict], got: list[int | None]) -> None:
    """Words the letters could not place (the OCR garbled the line) go by position. A loose word on a printed
    line whose other words are all one row's goes to that row. A row left without words takes the unread line
    in its place when, between the rows around it, there are as many unread lines as rows without words."""
    on_line: dict[int, set[int]] = {}
    for (_, line), g in zip(words, got):
        if g is not None and g >= 0:
            on_line.setdefault(line, set()).add(g)
    for k, (_, line) in enumerate(words):
        if got[k] is None and len(on_line.get(line, ())) == 1:
            got[k] = next(iter(on_line[line]))
    span: dict[int, list[int]] = {}  # row -> the printed lines of its words
    for (_, line), g in zip(words, got):
        if g is not None and g >= 0:
            span.setdefault(g, []).append(line)
    unread = sorted({line for (_, line), g in zip(words, got) if g is None})
    need = [i for i, r in enumerate(rows) if r["kind"] in ("E", "H") and i not in span and not r["extra"]]
    while need:
        run = [need.pop(0)]
        while need and not any(j in span for j in range(run[-1] + 1, need[0])):
            run.append(need.pop(0))
        above = max((max(v) for i, v in span.items() if i < run[0]), default=-1)
        below = min((min(v) for i, v in span.items() if i > run[-1]), default=10 ** 6)
        between = [line for line in unread if above < line < below]
        if len(between) == len(run):
            for i, line in zip(run, between):
                for k, (_, at) in enumerate(words):
                    if at == line and got[k] is None:
                        got[k] = i


def one_line(words: list[tuple[dict, int]], got: list[int | None]) -> dict[str, tuple[int, int]]:
    """Where the letters of two printed lines touch, Tesseract boxes a word over both lines. Such a word gets the
    half that does not lie on the rows above and below its own; failing that the height of the other words of its
    row, or its row's share of the room between the rows around it. A word of usual height that then stands on
    another line than its row is a stray of that line: it leaves the row (got -> None).
    Returns word id -> (top, bottom)."""
    tops = sorted(w["bbox"][3] - w["bbox"][1] for w, _ in words)
    if not tops:
        return {}
    usual = tops[len(tops) // 2]
    tall = lambda w: w["bbox"][3] - w["bbox"][1] > 1.5 * usual
    over = lambda a, b: max(0, min(a[1], b[1]) - max(a[0], b[0])) if a and b else 0
    mine: dict[int, list[int]] = {}
    for k, g in enumerate(got):
        if g is not None and g >= 0:
            mine.setdefault(g, []).append(k)
    span = {}  # row -> (top, bottom) by its words of usual height
    for i, ks in mine.items():
        ok = [words[k][0]["bbox"] for k in ks if not tall(words[k][0])]
        if ok:
            top, bottom = min(b[1] for b in ok), max(b[3] for b in ok)
            pad = max(0, usual - (bottom - top)) // 2  # "van" alone is lower than its line
            span[i] = (top - pad, bottom + pad)
    out, order = {}, sorted(mine)
    for n, i in enumerate(order):
        talls = [words[k][0] for k in mine[i] if tall(words[k][0])]
        if not talls:
            continue
        above, below = span.get(order[n - 1]) if n else None, span.get(order[n + 1]) if n + 1 < len(order) else None
        band = None
        box = (min(w["bbox"][1] for w in talls), max(w["bbox"][3] for w in talls))
        if box[1] - box[0] < 2.6 * usual:  # two lines: the upper or the lower one
            upper, lower = (box[0], box[0] + usual), (box[1] - usual, box[1])
            cost = [over(h, above) + over(h, below) for h in (upper, lower)]
            if abs(cost[0] - cost[1]) >= 5:
                band = upper if cost[0] < cost[1] else lower
                for k in mine[i]:  # a word of the row on the line of the row above or below is a stray
                    b = words[k][0]["bbox"]
                    if not tall(words[k][0]) and over(band, (b[1], b[3])) < 0.3 * (b[3] - b[1]) and max(
                            over(above, (b[1], b[3])), over(below, (b[1], b[3]))) > 0.5 * (b[3] - b[1]):
                        got[k] = None
        if not band and i in span:
            band = span[i]
        if not band:  # a run of rows without a word of usual height shares the room between its neighbours
            a = b = n
            while a > 0 and order[a - 1] not in span:
                a -= 1
            while b < len(order) - 1 and order[b + 1] not in span:
                b += 1
            boxes = [words[k][0]["bbox"] for j in order[a:b + 1] for k in mine[j]]
            top = span[order[a - 1]][1] if a else min(x[1] for x in boxes)
            bottom = span[order[b + 1]][0] if b < len(order) - 1 else max(x[3] for x in boxes)
            step = (bottom - top) / (b - a + 1)
            if step < 0.7 * usual:
                continue
            band = (round(top + (n - a) * step), round(top + (n - a + 1) * step))
        for w in talls:
            out[w["id"]] = (max(w["bbox"][1], band[0]), min(w["bbox"][3], band[1]))
    return {i: (t, b) for i, (t, b) in out.items() if b - t >= 0.5 * usual}


def upright(page: dict, skew: float, ym: float) -> dict:
    """The page with its word boxes moved to where they stand on the sheared strips."""
    words = []
    for w in page["words"]:
        dx = round(skew * ((w["bbox"][1] + w["bbox"][3]) / 2 - ym))
        words.append({**w, "bbox": [w["bbox"][0] - dx, w["bbox"][1], w["bbox"][2] - dx, w["bbox"][3]]})
    return {**page, "words": words}


def align(json_dir: str, work_dir: str, tsv_dir: str) -> None:
    """Write <tsv_dir>/pagina-NNNN.tsv for every page whose strips are read, and print what did not fit."""
    work, out = Path(work_dir), Path(tsv_dir)
    out.mkdir(parents=True, exist_ok=True)
    geometry: dict[str, dict] = {}
    for line in (work / "strips.tsv").read_text().splitlines():
        name, x0, x1, y0, _, skew, ym = line.split("\t")
        geometry.setdefault(name[:4], {"cols": [], "skew": float(skew), "ym": float(ym), "y0": int(y0)})["cols"].append((int(x0), int(x1)))
    heading = None  # the heading a page inherits from the page before it: lists run on across pages
    for stem, geo in sorted(geometry.items()):
        texts = [work / f"{stem}-{c}.txt" for c in range(1, COLUMNS + 1)]
        if not all(t.exists() for t in texts):
            heading = ("?", "?")
            continue
        page = json.loads(next(Path(json_dir).glob(f"*_{stem}.json")).read_text(encoding="utf-8"))
        furniture = layout(page)["furniture"]
        page["words"] = strip_words(page, work, stem, geo, furniture)
        lines = [f"# Page {stem} (printed p. {page.get('page_number')}), read from the scan by {MODEL} and tied to the "
                 f"words of pagina-{stem}.words.json.gz (Tesseract per column) by occupation_register_scan.py.",
                 "# !  columns: x ranges at mid height \t skew (px of x per px of y) \t mid height",
                 "# @  column (1-4)",
                 "# H  heading word ids (empty: continued from the column or page before) \t heading as printed \t written out",
                 "# E  word ids \t name \t initials \t name_prefix \t org \t notes \t old entry numbers whose hand "
                 "edits this row takes over",
                 "# D  old entry numbers \t why no row takes over their hand edits",
                 "# P  word ids \t old entry number: an advertisement the old reading had as an entry, kept as it is",
                 "# W  word id \t text \t x0,y0,x1,y1 (empty: the box is right): a word the OCR misread or missed, set by hand",
                 "# A  word ids \t letter of the alphabet above a group of headings",
                 "# Z  word ids \t reference under a heading (Zie ...)",
                 "# X  word ids \t page header, footer, advertisement, OCR noise",
                 "# U  word ids \t unresolved: look at the scan. The build refuses a page that has one.",
                 "!\tcolumns\t" + ",".join(f"{a}-{b}" for a, b in geo["cols"]) + f"\t{geo['skew']}\t{geo['ym']:.0f}"]
        lines.append(f"X\t{ids([w for w in page['words'] if w['id'] in furniture])}\tpage number, header, footer")
        if heading and heading[0] == "?":
            lines.append("U\t\tthe page before this one is not read yet: the heading it continues is unknown")
        stats = {"entries": 0, "headings": 0, "unread": [], "no_words": 0, "weak": 0, "bad": 0}
        columns = []
        for words, text in zip(column_words(upright(page, geo["skew"], geo["ym"]), geo["cols"], furniture), texts):
            rows = reading(text)
            got, _ = tie(words, rows)
            columns.append([words, rows, got, None])
        place(columns)
        heights = {}
        for words, rows, got, _ in columns:
            fill(words, rows, got)
            heights.update(one_line(words, got))
        for w in page["words"]:
            if w["id"] in heights:
                w["bbox"][1], w["bbox"][3] = heights[w["id"]]
        with gzip.GzipFile(out / f"pagina-{stem}.words.json.gz", "wb", mtime=0) as f:
            f.write(json.dumps(page["words"], ensure_ascii=False).encode("utf-8"))
        for c, (words, rows, got, _) in enumerate(columns, 1):
            lines.append(f"@\t{c}")
            if heading and not (rows and rows[0]["kind"] in ("H", "A")) and any(r["kind"] in ("E", "U") for r in rows):
                lines.append(f"H\t\t{heading[0]}\t{heading[1]}")
            loose = [w for (w, _), g in zip(words, got) if g is None]
            noise = [w for w in loose if len(chars(w["text"])) < 3]
            real = [w for w in loose if w not in noise]
            if noise:
                lines.append(f"X\t{ids(noise)}\t" + " ".join(w["text"] for w in noise))
            if real:  # OCR words the reading has no row for
                lines.append(f"U\t{ids(real)}\t" + " ".join(w["text"] for w in real))
                stats["unread"] += [w["text"] for w in real]
            for i, r in enumerate(rows):
                mine = [w for (w, _), g in zip(words, got) if g == i] + r["extra"]
                if r["kind"] == "H":
                    heading = (r["printed"], r["expanded"])
                    stats["headings"] += 1
                    lines.append(f"H\t{ids(mine)}\t{r['printed']}\t{r['expanded']}")
                elif r["kind"] == "E":
                    stats["entries"] += 1
                    stats["no_words"] += not mine
                    have = sum(len(chars(w["text"])) for w in mine)
                    if not 0.6 * r["n_chars"] <= have <= 1.5 * r["n_chars"]:  # for a look at the scan
                        stats["weak"] += bool(mine)
                        print(f"  check {stem} col {c}: {r['text']}  <-  {' '.join(w['text'] for w in mine) or '(no words)'}")
                    lines.append("\t".join(["E", ids(mine), r["name"], r["initials"], r["prefix"],
                                            "org" if r["org"] else "", r["notes"]]))
                elif r["kind"] == "U":
                    stats["bad"] += 1
                    lines.append(f"U\t{ids(mine)}\t{r['text']}")
                elif mine:
                    lines.append(f"{r['kind']}\t{ids(mine)}\t{r['text']}")
        (out / f"pagina-{stem}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{stem}: {stats['entries']} entries under {stats['headings']} new headings, {stats['no_words']} without "
              f"OCR words, {stats['weak']} weak, {stats['bad']} bad rows, unread {len(stats['unread'])} {stats['unread'][:12]}")


if __name__ == "__main__":
    cmd = {"strips": strips, "run": srs.run, "align": align}.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if not cmd:
        sys.exit(__doc__)
    cmd(*sys.argv[2:])
