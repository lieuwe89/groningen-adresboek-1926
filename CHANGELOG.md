# Changelog

All notable changes to this project. Format loosely follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); this project uses semver-style `MAJOR.MINOR.PATCH` with a leading `0.` while the data model is still settling.

## [0.37.0] — 2026-12-23

### Added
- Both books: a "Tip" button in the header. Visitors report a mistake or add information; the current page and entry are stored with it, name and email are optional. Tips are kept in `feedback.sqlite` on the data volume and read at `/nl/admin/tips`. `deploy/meld-tips.sh` sends a daily ntfy push when new tips wait.

### Changed
- Phones: the Info button in the header shows only its icon, so that the Tip button fits on the same row.

## [0.36.2] — 2026-12-04

### Added
- 1854 map: the gasworks of 1854 east of the Boterdiep (two gasholders, the works and two sheds, labelled "Gasfabriek (1854)"). It was built after the cadastre of 1832; the outline is traced from the town plan of Tietsema (1857) and squared, so it is approximate. Data only: the parcel file on the data volume (`~/projects/Kadaster`, `gasfabriek_1857.py`).

### Fixed
- 1854 map: a parcel file swapped on the data volume without a release stayed invisible for up to a day, because the URL only changes with the app version and Caddy sent `max-age=86400`. `deploy/groningen-1854.caddyfile` now sends `no-cache` for `/maps/*.geojson` (the browser revalidates, mostly a 304); tile sets keep a day, they get a new directory name. This release itself moves the URL to `?v=0.36.2`.

## [0.36.1] — 2026-12-04

### Added
- 1926 map: the layer panel has a switch "Verdwenen straten" that hides the vanished streets and their names. It is on by default; 1854 does not show it.

## [0.36.0] — 2026-12-04

### Added
- 1926 map: streets of the book that are gone today, as a dashed line with the name along it. A click opens a popup with the name and why the street vanished. Twelve streets to start with, traced by hand in RustGIS over the period map (source of the reasons: the Grunnlink claims). The lines were traced over the town plan of 1924, which lies 12 to 20 m off; they are shifted 12 m east and 16 m north and can still be 5 to 10 m off. The data is `/maps/verdwenen_straten_1926.geojson` on the data volume (`Book.vanishedStreets`); 1854 has no such layer.

## [0.35.2] — 2026-12-04

### Fixed
- 1926: the city-centre Molenstraat (Rademarkt to Radebinnensingel, pulled down in 1970 for the police headquarters) was merged into the Helper Molenstraat: `normalize_streets.py` mapped "Molenstraat" to "Helper Molenstraat", although the book prints both under their own heading (scan 0722). On the live data 52 entries stood on buildings in Helpman; they now carry "Molenstraat" and no building, like the other vanished streets. Two name-register entries (Y. Marringa, Wed. J. de Vries) do live in the Helper Molenstraat: the word "Helper" had landed in the occupation and is back in the street. The mapping is removed; `_pipeline/fixes/2026-12-04-molenstraat-centrum.py` repaired the live database (applied 2026-12-04).

## [0.35.1] — 2026-12-03

### Fixed
- 1926 pipeline: `config.SECTION_MAP` ended the street register two scans early (the scans run 4 ahead of the printed pages there, the map assumed 2), which is why scans 0802-0803 were extracted as occupation pages. The boundary now lies after scan 0803. The live data was already right since 0.35.0.

## [0.35.0] — 2026-12-03

### Changed
- 1926: the occupation register (scans 0804-0836, 33 pages) is read again from the scan and replaced on the live data, the way the street register was. The old extraction read the running head ("Dagelijksche dienst op Sneek, Lemmer, ...") and surnames as occupation headings, repeated entries and skipped lines: 771 entries stood under the running head, 2,664 of the 4,906 entries under a heading the page does not give that name, and 557 different "occupations" were in use. The register now has 6,512 entries under the 278 headings the book prints. 1,839 entries stand under another occupation than the old extraction gave that name on that page, 2,431 were not there at all (lines skipped, or a name misread beyond recognition), 2,242 keep their occupation.
- 1926: every page of the register got new word boxes. Each scan is cut into four upright column strips, Tesseract reads each strip, and every line of the reading is tied to those words. All 6,512 entry boxes sit on their own line; the words of 6,511 spell the entry's name (the one that does not is the advertisement on scan 0805, kept as the entry it was).
- 1926: scans 0802 and 0803 are the last two pages of the street register (Zuiderpark to Zwanestraat), not occupation pages. They are read as street pages and moved to that section: 217 entries, 202 on a building (the old reading had 253 entries there, none on a building).
- 1926: firms in the occupation register are organizations (564 entries), as in the street register; they are their own search result. The 16 banks that print their address keep it, with their building and their person.
- 1926: a person whose only mention is in the occupation register takes its occupation from that entry again; 1,380 persons showed the old, wrong heading.

### Added
- `_pipeline/scripts/occupation_register_scan.py` cuts an occupation page into column strips (`strips`), has them read (`run`) and ties the reading to the OCR words (`align`), into `_pipeline/fixes/occupation-register/pagina-NNNN.tsv` and its words file.
- `_pipeline/fixes/occupation_register_page.py` builds a page from its `.tsv` (`build`) and replaces it on a live DB (`apply`, the street register's). New row kinds in the `.tsv`: `W` sets a word the OCR misread or missed by hand (235 words, each checked on the scan), `P` keeps an advertisement the old reading had as an entry.
- `street_register_page.py`: a payload may bring the page's words, moves a street page that was filed under another section, and refreshes the name and occupation of the persons an occupation page touches.

## [0.34.0] — 2026-12-03

### Changed
- 1926: the 36 street-register pages that carry hand edits are read again from the scan too, and replaced on the live data. That finishes the street register: every page is now the scan reading (0.32.0 did 154 pages, 0696-0698 were done by hand). The 36 pages go from 4,874 to 5,208 entries, 4,530 of them on a building (was 3,575 after 0.33.0, 987 before it). The whole street register has 27,500 entries, 24,151 on a building (88%; 38% before 0.32.0).
- 1926: the hand edits of those pages moved with their entries. Each of the 494 edited entries was matched to its line in the new reading: 492 edit records now sit on 431 entries (the old extraction listed some lines twice), with their date; 212 entries keep "verified". Two edited entries were no line of the page and had nothing to move. Where an edit and the scan disagree the scan stands, 55 fields in all: 36 street names that were written out on top of a wrong street of the old extraction (Boterdiep entries filed under the Nieuwe Boteringestraat, Nieuwe Kijk in 't Jatstraat under Oude), two more streets and eight house numbers that scan and name register give otherwise, and three firm names spelled other than printed. The 16 hand-drawn boxes are replaced by the boxes of the reading.

### Added
- `street_register_page.py`: a page with hand edits is no longer refused when its `.tsv` names the row that takes each edit over (last column of the `E` row) or drops it (`D` row). An edit made after the build still stops the page. The old overrides file goes to the backup folder as `<page>.overrides.json`.
- `occupations.tsv`: 673 more abbreviations written out (4,668).

## [0.33.0] — 2026-12-03

### Changed
- 1926: on the 36 street-register pages that carry hand edits (0.32.0 left them alone), an entry without a pand gets the street it stands under and, where the BAG has the address, its pand. 3,066 entries change and 2,777 get a pand: those pages go from 987 to 3,575 of 4,874 entries linked, the whole street register from 20,419 to 23,196 of 27,166 (75% to 85%). `_pipeline/fixes/2026-12-02-straat-leesvolgorde.py` changes entries in place: no entry is renumbered, so the overrides of these pages keep their meaning. The street is the one heading under which the scan reading of the page (`street-register/blocked/`) has the entry's surname at its house number. Without such a row it is the street where the name register lists that surname at that number, when a neighbour in reading order stands in that street too. Where both sources speak they name the same street for 2,365 of 2,540 entries; the rest is a name-register street that lost "Nieuwe", "Oude" or "Verlengde", and the scan wins. A street an admin edited stays, and so does the street of a page replaced in 0.32.0 (there an entry can only gain a pand: 189 do). Reading order alone is not applied: of the entries it would place, about 7% stand in another street on the scan. 820 persons merged with their name-register person.
- `match_addresses.py`: the BAG index and the lookup of one address are functions (`build_vbo_index`, `find_pand`), so a fix on a live DB uses the same matcher. No change in what it matches.

## [0.32.0] — 2026-12-03

### Changed
- 1926: 154 pages of the street register are read again from the scan and replaced on the live data, the way pages 0696-0698 were done by hand on 2026-12-02. The old extraction dropped columns, repeated blocks and filed entries under the wrong street. The street register goes from 22,223 to 27,166 entries; 20,419 of them stand on a building (75%, was 8,385 or 38%). Left alone: 36 pages that carry a manual correction (their readings wait in `_pipeline/fixes/street-register/blocked/`), the three pages done by hand and the advertisement pages.
- 1926: house numbers keep the inner numbering the book prints as a superscript ("47¹", "102⁶a"); the link to a building uses the number in front of it.

### Added
- `_pipeline/scripts/rank_street_register.py` ranks the street-register pages by extraction damage.
- `_pipeline/scripts/street_register_scan.py` cuts a scan into column strips, has them read, and ties every line of the reading to the OCR words of the page (`pagina-NNNN.tsv`).
- `_pipeline/fixes/street_register_page.py` replaces a page on a live DB from its `.tsv` (`build`, `apply`). One script for all pages; it refuses a page somebody edited. `_pipeline/fixes/street-register/occupations.tsv` writes out 3,995 occupation abbreviations.

### Fixed
- 1926: an entry without a building no longer takes the point of another street or of the town centre from the old geocoding ("Nieuweweg" lay in the Nieuwe Blekerstraat, "Sluisstraat" in Zuidbroek); an entry on a building lies on that building.

## [0.31.3] — 2026-12-02

### Fixed
- Deploy: the image pull on the VPS gets up to five tries (was two), 15 seconds apart. ghcr.io over IPv6 reset the connection twice in a row on v0.31.1, which left 1854 a version behind.

## [0.31.2] — 2026-12-02

### Fixed
- 1926: a title without a space after its period ("Mej.J.A.M.") is recognised as a title too. Four entries got it moved to the prefix: Mej. J.A.M. Admiraal (three times) and Mej. T. de Groot.

## [0.31.1] — 2026-12-02

### Fixed
- Deploy: the 1926 and 1854 jobs run one after the other (`max-parallel: 1`). Side by side on one host, the pull of one job broke on the pull or prune of the other ("failed to extract layer ... no such file or directory"), which left 1854 a version behind.

## [0.31.0] — 2026-12-02

### Changed
- 1926: a title stands in the name prefix, not in the initials. The extraction wrote "Wed. J." in the initials of 2,278 entries; they now read initials "J." with prefix "Wed." (Weduwe), as most entries already did. A title joins the titles the prefix has, before a tussenvoegsel ("Wed. Dr.", "Mej. v. d."), and is written out from a fixed list (Mr. is Meester). 1,772 persons lost the doubled title in their name ("Wed. G. Weduwe Ronner" is "G. Weduwe Ronner"). `_pipeline/scripts/move_titles.py` does it on a live DB and `build_db.py` on a rebuild; the page JSON stays as extracted.

## [0.30.12] — 2026-12-02

### Changed
- 1926: the three page-rewrite scripts (`_pipeline/fixes/2026-12-02-pagina-0696.py`, `-0697.py`, `-0698.py`) pick the person of an entry with the comparison of `cluster_persons.py`, so a title in the initials no longer starts a new person when a page is applied again. `apply` now needs `cluster_persons.py` next to the script on the target host. No data changed.

## [0.30.11] — 2026-12-02

### Fixed
- 1926: the person matching leaves Jhr., Ir. and Drs. at the front of the initials out of the comparison too. One more person merged on the live data (Jhr. A. J. B. Verheijen); 31 entries carry such a title in the initials.

## [0.30.10] — 2026-12-02

### Fixed
- Deploy: the image prune at the end of the VPS deploy no longer fails the job. The 1926 and 1854 jobs run at once on the same host and Docker refuses a second prune ("a prune operation is already running"), which turned the 1854 job red after the container was already updated.

## [0.30.9] — 2026-12-02

### Fixed
- The building counts on the map stay right after an address edit. The admin now recounts `buildings.entry_count` when an entry moves to another pand, and `apply_admin_fixes.py` does the same for every pand a CSV fix touches; before, the old pand kept the entry in its count.

## [0.30.8] — 2026-12-02

### Fixed
- 1926: the person matching also leaves Dr., Mr., Ds. and Prof. at the front of the initials out of the comparison, as it does Wed. and Mej. since 0.30.7. "Ds. H. Biesma" and "H. Biesma" with prefix "Ds." are one person; 39 more persons merged on the live data.

## [0.30.7] — 2026-12-02

### Fixed
- 1926: a widow or a Mej. listed in both registers is one person again. The extraction writes "Wed." and "Mej." either as a prefix or at the front of the initials (about 2,000 entries), and the person matching compared the initials as written, so "Wed. F. Clei" in the street register and "F. Clei" with prefix "Wed." in the name register stayed apart. `cluster_persons.py` leaves a leading Wed./Mej./Mevr./Gez. out of the initials; entries that differ only by the title must carry the same title, so "Wed. J. Kramer" does not join the "J. Kramer" next to her. `cluster_persons.py merge <db> --write` merged the persons this kept apart on the live data: 318 of 46,270.

## [0.30.6] — 2026-12-02

### Fixed
- 1926: R. Müller and J. R. Tholen on street register p. 691 stand on the two lines under "1 S. de Beer" without a number of their own, so the extraction left their number empty. Both are at Gedempte Kattendiep 1 now, on the same pand (`_pipeline/fixes/2026-12-02-kattendiep-0695-nummer-1.csv`).

## [0.30.5] — 2026-12-02

### Fixed
- 1926: the six Kattendiep entries at the foot of street register p. 691 had the street written out as "Gedempte Kattendiep (Ged.)" and matched no address. They read "Gedempte Kattendiep" now, as p. 692 continues the street; numbers 1, 5 and 7 sit on the pand of their name-register entry (`_pipeline/fixes/2026-12-02-kattendiep-0695.csv`, through `apply_admin_fixes.py`).

## [0.30.4] — 2026-12-02

### Fixed
- 1926: 21 entries of street register p. 693, Kerklaan 34 and 38-62, were linked to panden of the Kerklaan in Haren by the rewrite of 0.30.2. The BAG lookup of `_pipeline/fixes/2026-12-02-pagina-0697.py` now keeps to the old gemeente Groningen, as the p. 692 script does; the payload is rebuilt (122 entries linked to 74 panden) and `apply` accepts a corrected payload over an earlier one and removes the Haren panden it had added.

## [0.30.3] — 2026-12-02

### Fixed
- 1926: street register p. 692 is rewritten from the scan, as p. 693 and 694 were. The extraction had kept 91 rows for 76 of the page's 138 entries: it dropped the whole third column (Kerklaan 33-107a), left Kattendiep (Ged.) 11-38 without a street, cut 12 entries into two rows and turned the "Loopt van ..." lines into entries. The page lists each entry once now, in reading order; 134 are linked to 71 panden (`_pipeline/fixes/2026-12-02-pagina-0696.py`). The BAG lookup of this script keeps to the old gemeente Groningen, because Haren has a Kerklaan too.

## [0.30.2] — 2026-12-02

### Fixed
- 1926: street register p. 693 is rewritten from the scan, as p. 694 was. The extraction had kept 39 entries where the page has 147: it dropped Kerklaan 2-40 and 66-118 and most of Kerkstraat (Helpman), left Kerklaan 107b-127 without a street, and filed Kerklaan 42-64 under Kerkstraat (Helpman) and Kerkstraat (Helpman) 2-10 under Klaverpad. The page lists each entry once now, in reading order; 122 are linked to 77 panden (`_pipeline/fixes/2026-12-02-pagina-0697.py`).

## [0.30.1] — 2026-12-02

### Fixed
- 1926: street register p. 694 is rewritten from the scan. The extraction had dropped column 2 (Voor v/m. Kleinpoortje 9-12a and both 't Kloosters), filed the tail of Klaverpad under Kerklaan and repeated the Kleine gang (Schuitendiep) block five times under Butjesstraat: 156 entries where the page has 144. The page lists each entry once now, in reading order; 89 are linked to 40 panden. `_pipeline/fixes/2026-12-02-pagina-0698.py` replaces a page as a whole from a transcription tied to the OCR word ids, and refuses a page that has an override, an edit or a flag, because entry ids are positional.
- 1926: Voor 't voormalig Klein Poortje is linked to BAG. The book prints the street as "Voor v/m. Kleinpoortje", "Kl. Poortje" and more, and v/m was expanded as "Voorheen"; every spelling now normalises to the name BAG still has, and three bestelhuis addresses in the beurtveer tables are corrected (`_pipeline/fixes/2026-12-02-klein-poortje.py`).

## [0.30.0] — 2026-11-30

### Changed
- 1854: for a wijk number that Grunnlink gives several addresses for, the address of today comes from one Grunnlink row: the row in the street the book prints, and none when no row matches (the owner's rule, judged per entry in `output/omnummering/paarreview*.csv`). Before, the first street and the first number were taken apart, which gave 38 entries an address Grunnlink never names (A 163 was looked up at "'t Klooster 14"; the rows are 't Klooster 7 and Hardewikerstraat 14). 60 entries change: 36 move, 12 gain a point, 5 lose theirs, 7 keep their yard on another ground. 2,496 on the map, on 1,377 yards.

### Fixed
- 1854: the address of today shown with such an entry follows the chosen row ("Grote Markt 39", was "Gelkingestraat / Grote Markt 2 / 39"); where no row was chosen, every Grunnlink row shows as its own pair. 67 texts.
- 1926: street-register highlights no longer run across columns. Word ids run across a printed row while OCR lines are per column, so an entry could take a line from the neighbouring column (Groenhof on p. 678 spanned the page). `pipeline/columns.py` drops such lines in `align_page`; `scripts/fix_column_bleed.py` applied it to the live JSON and DB: 6,902 entries, page-wide boxes 5,135 → 418. Name and occupation registers are not filtered.
- 1926: the residents of Dr. C. Hofstede de Grootkade on p. 678 (36 per the golden page) were listed as Hoendiepskade, some twice. 42 entries corrected through `scripts/apply_admin_fixes.py` and `_pipeline/fixes/2026-11-28-hofstede-de-grootkade.csv`: street, shifted house numbers, location and person; matching name-register persons merged (Groenhof is one person again). Duplicates stay visible until the street register is re-extracted.

## [0.29.0] — 2026-11-28

### Added
- 1854: entries on the Spilsluizen get their yard of 1832 from Grunnlink's quay table (Grunnlink v0.48, method on its page /omnummering/kades): noordzijde 1-9 and zuidzijde 3-11 of the 1899 numbers, as approximate. 8 more entries go on the map. The refreshed Grunnlink answers also bring its register parcels for three entries on the Schuitendiep (D 71, D 73, D 73a): 2,472 on the map, on 1,350 yards. Boterdiep gets no yard from that table.
- `omnummer_wijkadressen.py --refresh-sides` asks Grunnlink again for every wijk number on a quay side; the matcher stops before it changes anything when the quay yards are missing from the cache.

### Fixed
- 1854: a house number of 1899 that Grunnlink gives with a quay side is no longer looked up as today's number, unless a quay rule converts it. Ten entries were linked that way (K 3 via "Guldenstraat 2", D 111 via "Peperstraat 14", X 51 via "Winschoterdiep 14"): eight move to an approximate yard, two lose their link (X 51).

## [0.28.1] — 2026-11-17

### Changed
- Both books: phones open on the map instead of the search panel (owner decision). A link to one entry still opens on the scan.

## [0.28.0] — 2026-11-17

### Added
- Both books: a phone layout below 768px. One panel at a time, with a bar at the bottom for Search, Map and Scan; a chosen result or a mention in the building card brings the scan to the front. The text blocks are scaled up 1.3x, the header folds into two rows, and the map cards on the info page stack. Wider screens are unchanged: every visible element on the main page and the info page keeps its position, size and type at 1280x800, in both books.

### Changed
- Phones no longer show "works best on a larger screen" in the welcome window, nor the admin button, the coordinates and the footer (the footer stays on the info page).
- The tour popup stays within the screen on narrow displays.

## [0.27.0] — 2026-11-16

### Added
- 1854: Grunnlink v0.42 gives the parcel of 1832 for wijk A to S (was T only), from the population registers of 1830/1840 and the owner tables. 163 more entries go on the map through it, quays included. On the 434 exact links that also have such a parcel, 350 lie on the same or the adjoining yard and 50 further than 10 m, so these entries stay approximate.

### Changed
- 1854: an exact link through today's address goes before Grunnlink's parcel; the parcel fills in where today's address gives no exact yard. Before, the parcel went first, which with parcels for all wijken would have turned hundreds of exact links into approximations.

## [0.26.0] — 2026-11-16

### Added
- 1854: unlinked entries between two wijk numbers that Grunnlink places, also numbers the book never prints, go on the nearer neighbour's yard as an approximation (R. Weeshuisstraatje A 39 between A 37 and A 40). The neighbours lie at most 3 numbers away, their yards within 15 m, and Grunnlink puts one of them in the street the book prints. 53 entries; hold-out on the exact links: 39 of 697 further than 10 m.
- 1854: an unlinked entry goes to the yard of the same person (surname and first initial) placed elsewhere in the book in the same street, as an approximation. 7 entries, mostly a misread digit (H 30/50, F 280/180, P 97/79).
- An entry on the map without an address of today shows "pand verdwenen, geen huidig adres".

### Changed
- 1854: the street review no longer decides anything (owner decision): its verdicts were not backed by sources. Where the book prints another street than Grunnlink, Grunnlink's street counts, as it did for streets nobody reviewed. 30 entries gain today's address.
- 1854: neither new rule touches an entry where the book and Grunnlink give different streets (Martini Kerkhof C 117: the book against the Omnummerboek's Schuitendiep). Two sources disagree there; it stays unlinked until a third settles it.

## [0.25.1] — 2026-11-16

### Changed
- 1854: where Grunnlink gives other houses than when a street in the street review was judged, the review no longer rejects Grunnlink's street; Grunnlink's current answer counts (owner decision). Five entries gain today's address: Stoeldraaijerstraat O 215 (Boterdiep) and Buiten Heerepoort Z 51/72/73 (Hereweg); Z 51 goes on the map at Hereweg 21.

## [0.25.0] — 2026-11-16

### Added
- 1854: a wijk number for which Grunnlink gives the parcel of the 1832 cadastre itself (`parcel1832`, from the population registers of 1830/1840 matched to the owner tables) goes straight to that parcel, as an approximation. 25 entries in wijk T, a wijk renumbered in 1878 where the detour through today's address fails.
- 1854: the owner tables of 1832 (OAT), transcribed from the RCE scans, as a check on the links. Where the only namesake in the street owns the linked yard the link is confirmed; where he owns the yard next door the entry moves there as an approximation; an unlinked entry is placed on the one yard in its street whose owner has its surname and first initial, for surnames that own at most eight yards in town. The tables record ownership, not use, so nothing rests on them as exact. Skipped when `output/oat/oat_groningen.csv` is absent.

### Changed
- 1854: the quay conversion takes the side from Grunnlink (`side`, "noordzijde") instead of deriving it from the wijk, and converts only within the range of house numbers it was fitted on.
- `omnummer_wijkadressen.py` writes `side`, `parcel1832` and `parcel_certainty` to `addresses.csv`.

## [0.24.3] — 2026-11-15

### Fixed
- Clicking a house on the map could give a 404. Browsers kept the list of houses (`/api/buildings`) for a day, plus a week of stale use, and after a database rebuild that list held house ids that no longer exist. The list now carries an ETag and is revalidated on every load (a cheap 304 when nothing changed), so a rebuild on the server reaches visitors at once. The map also adds the release version to the URL, so browsers that still hold the old list drop it.

## [0.24.2] — 2026-11-15

### Fixed
- 1854: the parcels of 1832 lay about 5 m west and 2 m south of the modern map. HisGIS itself is off by that much in the inner city (measured against the facades of BAG buildings from before 1900 in 25 squares of 250 m; after the shift the median deviation per square is about 1 m). The parcels, the cadastral plans and the 1857 city map all move 5.0 m east and 1.75 m north; the A-kerk outline comes from the BAG and stays put. New tile directories (`kadaster1832ga-v2`, `tietsema1857-v2`), so no browser mixes old and new tiles.
- 1854: entries re-linked to the shifted yards. 95% of the exactly placed address points now fall inside a yard (was 74%), yards with three or more wijk numbers went from 39 to 30, and 2,269 entries are on the map (was 2,276: 12 lost their yard within 8 m, 5 gained one).

## [0.24.1] — 2026-11-15

### Fixed
- 1854: returning visitors kept the old parcel file for a day after it was replaced, so the churches of 0.23.0 did not show; a hard reload did not help, because the map fetches the file from a worker. The URL of the file now carries the release version.

## [0.24.0] — 2026-11-15

### Added
- 1854: more entries on the 1832 map, placed as an approximation. Where the parcel number runs along with the wijk number (wijk K 191-195 on parcels K 236-240), the parcel follows from the number (`parcel_run`); an unlinked wijk number next to a linked one goes on the neighbour's yard (`interpolate`). Both are tested against the exactly placed numbers at every run; the outcome is in `match.json` under `_summary.holdout`.

### Changed
- 1854: an entry whose address point of today falls on a church, a bare yard, a garden or a bleaching field of 1832 is no longer placed there: it goes to the parcel its wijk number points at, else to the nearest premises within 8 m, as an approximation. Warehouses, stables and workshops keep their entries; the book is a trade directory.
- 1854: a yard that collects three or more wijk numbers (moved street lines, one modern building) is no longer shown as exact; its entries are approximate.
- The yard panel says "Ligging bij benadering: dit erf of een erf vlakbij".

### Fixed
- 1854: the present-day address of entries on the seven quay streets showed the house number of 1899. It now shows today's number with a "±" where it could be converted, and the street alone elsewhere.

## [0.23.0] — 2026-11-15

### Added
- 1854: churches and public buildings stand out on the map. 101 parcels of 1832 with a public use (kerk, raadhuis, hospitaal, waag, wachthuis, koornmolen and the like) are drawn in rose with the kind the cadastre gives them, shown when zoomed in. Martinikerk, A-kerk and Nieuwe Kerk, each one parcel with its churchyard, get an outline of their own and a name from the overview on (two from HisGIS, the A-kerk from the BAG). The parcels were in the file all along, but without an entry in the book they were beige on beige.

## [0.22.0] — 2026-11-15

### Added
- 1854: entries on four quay sides (Noorderhaven N.Z., Damsterdiep N.Z. and Z.Z., Schuitendiep O.Z. from nr 44) are placed on the 1832 map again, as an approximation. Each quay side had its own house numbers 1..N in 1899; `match_kadaster_1832.py` converts them to today's odd/even number per side. The yard panel says "Ligging bij benadering: dit erf of het erf ernaast" for these entries (`geocode_type = 'approx'`).

## [0.21.4] — 2026-11-15

### Fixed
- `og:type` is `website` again, not `article`; the `article:*` tags are gone. `author` and `publish_date` stay.

## [0.21.3] — 2026-11-15

### Added
- Link previews carry an author and a publish date (`author`, `publish_date`, `article:published_time`).

## [0.21.2] — 2026-11-15

### Changed
- Both books have a description of more than 100 characters; LinkedIn asks for that length in link previews.

## [0.21.1] — 2026-11-15

### Added
- Link previews: both books send `og:image` (a 1200×630 screenshot of the site), `og:title` and `og:description`, so LinkedIn and other sites show a card.

### Fixed
- 1854: the building card follows the selected person.

## [0.21.0] — 2026-11-14

### Added
- 1854: a modern map layer, "Modern (OpenStreetMap)", under Kaartlagen. It covers the same area as the HisGIS parcels of 1832 and is cut off at that edge.

## [0.20.4] — 2026-11-13

### Changed
- 1854 opens with only the parcels and the yards with entries. The city map of 1857 and the cadastral plans of 1832 load when a visitor picks them under Kaartlagen.

## [0.20.3] — 2026-11-13

### Added
- The info pages of the two books point to each other: 1854 to groningen-1926.lieuwejongsma.nl and 1926 to groningen-1854.lieuwejongsma.nl, in Dutch and English.

## [0.20.2] — 2026-11-13

### Changed
- 1854: all cadastral sheets now come from the Groninger Archieven. A 1, B 1 and D 2 are fitted on the original scans (the image bank holds them next to its rectified images), so the RCE scans are no longer needed and D 2 lies within a metre of the parcels instead of eleven.
- 1854: the layer that switches from the 1857 map to the cadastre is now called "Beide, wisselt bij inzoomen"; its old name read as a second "Plattegrond 1857".

### Fixed
- `kaart_ligging.py` stopped after two rounds of tile fitting, before a strongly skewed sheet (D 2) had settled; it now goes on until the fit stands still.

## [0.20.1] — 2026-11-13

### Changed
- 1854: the cadastral plans are now the Groninger Archieven's own copies (toegang 44): cleaner sheets, a little sharper in the inner city, and sheet D 2 is there. Sheets A 1 and B 1 stay with the RCE scans, because the archive's rectified images of those are bent and cannot be fitted on the parcels.

## [0.20.0] — 2026-11-13

### Added
- 1854: W. Tietsema's city map of 1857 (Groninger Archieven) as the overview. Zoomed out the map shows it, zoomed in the cadastral plans of 1832 take over; both are also available as layers of their own.
- A historic layer can carry a second raster with its own zoom range (`over` and `show` in `lib/historicMaps.ts`).
- Pipeline: `kaart_ligging.py` fits a rectified image-bank map on the HisGIS parcels (the bank's own placement was 18 m off in the centre for the 1857 map); `kaart_tegels.sh` tiles any set of fitted maps.

### Changed
- 1854: outlines of yards with entries thin out on the overview.

## [0.19.0] — 2026-11-12

### Changed
- 1854: the map now shows the cadastral plans of 1832 themselves (thirteen scanned sheets from the Cultural Heritage Agency, public domain) as a tile layer over the HisGIS parcels, on by default. The house outlines traced from those scans are gone: too many houses were missing and the edges were ragged.
- 1854: yards with entries are outlined in Prussian blue and drawn heavier, so they stand out against the red and pink of the plans.
- Historic map layers can be XYZ tile sets as well as COGs, and one can be marked as shown by default (`lib/historicMaps.ts`).

### Added
- Pipeline: `minuutplan_ligging.py` (where each sheet lies, which parcels are drawn on it) and `minuutplan_tegels.sh` (GDAL: warp, cut, mosaic, WebP tiles).

## [0.18.0] — 2026-11-12

### Added
- **A second address book from the same codebase: the trade directory of 1854.** `NEXT_PUBLIC_BOOK` picks the book at build time (`lib/book.ts`); each book has its own image, data volume, texts (`messages/books/`), theme (`html[data-book]`) and favicon. Deployed at `groningen-1854.lieuwejongsma.nl`.
- 1854: ward addresses (wijk letter + number) are converted to present-day addresses with Grunnlink; cards and panels show both.
- 1854: the map is the cadastre of 1832 (HisGIS parcels, house outlines from the cadastral plans) and entries are placed on its yards.
- Pipeline: per-book configuration (`ADRESBOEK_BOOK`, `_pipeline/books/`), scans and word boxes straight from an archive PDF.

### Changed
- Palette colours in components are theme tokens instead of hex literals, so a book theme can re-value them. No visible change for 1926.
- The deploy workflow builds one image per book.

## [0.17.3] — 2026-09-16

### Changed
- Info page: "Why are many addresses not on the map?" now gives real numbers (26% of entries with an address still unlinked: ~8,300 unknown house numbers, ~2,000 not located, ~700 in vanished streets, ~200 without a number) and credits GrunnLink for the street-name translation table. Street-name-change bullet updated to match.
- Copy pass: em dashes in UI labels, page title and info text replaced by colons or split sentences; stiffer phrasing simplified; "de Groninger Archieven".

## [0.17.2] — 2026-09-16

### Changed
- Back to the Carto `dark_nolabels` basemap, now with a free Carto basemaps API key (referrer-restricted), replacing the Esri stopgap from 0.17.1.

## [0.17.1] — 2026-09-16

### Fixed
- Map basemap showed a tiled "API KEY REQUIRED" watermark: Carto now watermarks keyless `basemaps.cartocdn.com` tiles. Switched to Esri World Dark Gray Base (keyless), dimmed with `raster-brightness-max` to keep the dark look.

## [0.17.0] — 2026-09-16

### Added
- Historical street renames from Grunnlink in the BAG matcher (`HISTORICAL_RENAMES` in `match_addresses.py`), e.g. Coehoornstraat→Geulstraat, Zuiderbinnensingel→Coehoornsingel, Hoornsche dijk→Paterswoldseweg.
- `apply_bag_matches.py`: add (or, with `unlink`, remove) building links in a live DB without a rebuild.

### Data
- Prod: +4,726 entries linked to a BAG building, +890 buildings on the map (426 via renames, the rest from a match run that was stale since the May street normalisation).
- Prod, second pass: 30 Houtstraat links removed (vanished street, not Houtzagersstraat); Hoornsche dijk moved from today's Hoornsedijk to Paterswoldseweg (+235 links). Totals: 32,836 linked entries, 10,737 buildings.

## [0.16.0] — 2026-06-28

### Added
- "Only buildings ≤ 1926" map toggle. Derives a 1926 building footprint layer from present-day BAG by filtering `oorspronkelijkBouwjaar ≤ 1926` — a survivorship proxy (buildings that stood in 1926 and survive today), no HISGIS dataset needed. 7637 of 9760 record-linked panden (78%) qualify.
- `bouwjaar` now persisted on `buildings` (schema + INSERT in `build_db.py`), surfaced through the buildings GeoJSON API (`buildingsGeoJsonCore.ts` type + property, `buildingsGeoJson.ts` SELECT) and applied as a client-side MapLibre filter on `buildings-fill`/`buildings-line` (`["<=", ["to-number", ["get","bouwjaar"], 99999], 1926]`, `to-number` fallback drops null years). Toggle in `MapPanel.tsx`/`MapView.tsx`; labels in `messages/{nl,en}.json`.

### Notes
- Caveats inherent to the survivorship approach: misses panden demolished or rebuilt after 1926, and dirty BAG years (medieval placeholders like 1050 — harmless here, still ≤ 1926).

## [0.15.0] — 2026-06-10

### Changed
- Caddy now serves `/tiles/*` and `/maps/*` straight from `/srv/data/groningen-1926/` with immutable cache headers — map pan/zoom tile bursts no longer hit the Node container. Fallback proxy wrapped in `handle`; `encode zstd gzip` replaces gzip-only.
- `listSections()` and `listStems()` results are memoized (DB-file inode+mtime / JSON-dir inode+mtime keys, same pattern as the buildings GeoJSON cache). The `/api/sections` health check no longer runs its GROUP BY every 30s.
- Read DB handle gets `mmap_size = 128 MB` and a 16 MB page cache.
- shepherd.js is dynamically imported when the tour starts instead of shipping in the main client bundle; its base CSS moved to the locale layout (before `shepherd-theme.css`, which overrides it).

### Removed
- `.github/workflows/fly-deploy.yml` — Fly app is destroyed, VPS is canonical. `fly.toml` stays for now because `scripts/sync-overrides.mjs` still reads it.

## [0.14.2] — 2026-05-24

### Changed
- Static prompt registry at `_pipeline/pipeline/prompts/__init__.py`. `PROMPT_FILES` dict maps section keys to template filenames; `pipeline.llm` imports + validates at module load so a missing/renamed template fails at import instead of dispatch. Closes the codebase-graph "island" around the prompt files (they used to be loaded purely by dynamic string lookup).
- Admin route protection contract at `lib/adminRouteContract.ts`. `middleware.ts` and `app/[locale]/login/page.tsx` now import `ADMIN_PROTECTED_PATTERNS`, `ADMIN_BYPASS_PREFIXES`, `ADMIN_LOGIN_API_PATH` from this single source instead of duplicating regex/strings. `isAdminRoute()` refactored to iterate the contract; semantics identical.
- JSDoc cross-refs added to every admin `page.tsx` + the admin layout pointing to `middleware.ts` and the contract, so editors discover the auth gate without grep.
- `lib/admin-session.ts` gained a header docstring describing the cookie/HMAC contract and its consumers, plus a re-export of `ADMIN_LOGIN_API_PATH` for convenience.

## [0.13.0] — 2026-05-14

### Added
- Fuzzy search with Levenshtein re-ranking on top of SQLite FTS5 hits, toggled by a checkbox in the search sidebar. Helps surface OCR variants and historic spellings that exact FTS misses.

## [0.12.0] — 2026-05

### Added
- Info page: "Waarom 1926?" section explaining the choice of year, plus contextual links and a footer that surfaces the running app version.

## [0.11.7] — 2026-05

### Fixed
- Layer switcher now lists historic map layers oldest-to-newest so the chronology reads naturally.

## [0.11.6] — 2026-05

### Fixed
- Admin "Statistieken" link uses `proxyPath` so it resolves correctly when the app is served under the `playground.lieuwejongsma.nl/groningen-1926` proxy prefix.

## [0.11.5] — 2026-05

### Changed
- `/admin/missing-numbers` now restricts the street list to BAG-validated streets, eliminating noise from unverified entries.

## [0.11.4] — 2026-05

### Fixed
- `DigitsFilter` extracted into its own client component to satisfy React 19's stricter RSC serialization rules.

## [0.11.3] — 2026-05

### Fixed
- Admin route detection moved from `usePathname` to a layout-scoped React context — `usePathname` is unreliable under the playground proxy.

## [0.11.2] — 2026-05

### Fixed
- Header `isAdmin` flag now derived from `window.location` so it survives the proxy rewrite.

## [0.11.1] — 2026-05

### Fixed
- Cookie auth made proxy-aware (path/domain attributes); dropped a probe round-trip that was confusing the iframe.

## [0.11.0] — 2026-05

### Changed
- **Replaced Basic Auth with a signed cookie session** for the admin panel. Basic Auth's 401 dialog was being suppressed by Chrome inside the cross-origin `playground.lieuwejongsma.nl` iframe, which manifested as "login disappears + reappears empty". A standard `/login` form + HTTP-only cookie sidesteps the iframe restriction.

## [0.10.0] — 2026-04

### Added
- Unlinked-bbox selection in the per-page admin editor: pick a region with no linked entry and resolve it inline.
- "Skip" button in the admin queue for entries that aren't worth correcting.
- Override-data plumbing so manual edits round-trip through the JSON override store.

## [0.9.0] — 2026-04

### Added
- BAG coverage section on the stats dashboard.
- New `/admin/missing-numbers` tool to find gaps in house-number coverage per street.

---

For history before v0.9.0 see the git log (`git log v0.8.7`).
