// One codebase, one deployment per address book. NEXT_PUBLIC_BOOK picks the book
// at build time (it is inlined into the client bundle), so every book gets its
// own image/build; data comes from DB_PATH / JSON_DIR as before.
//
// Texts:  messages/books/<id>.<locale>.json override messages/<locale>.json.
// Theme:  html[data-book="<id>"] in app/globals.css re-values the colour tokens.

export interface Book {
  id: string;
  year: number;
  title: string; // <title>
  description: string;
  favicon: string;
  /** First public release, ISO date; link previews (LinkedIn) show it. */
  publishDate: string;
  startStem: string; // page the home route opens
  adminStartStem: string;
  /** Show the "only buildings built ≤ year" toggle (BAG bouwjaar is unreliable before ~1900). */
  builtBeforeFilter: boolean;
  /** Carto raster basemap id. */
  basemap: "dark_nolabels" | "light_nolabels";
  /** Building footprint colour on the map (maplibre paint cannot read CSS variables). */
  mapAccent: string;
  /** Period vector base (GeoJSON under /maps) drawn instead of the Carto raster; null = Carto. */
  vectorBase: { parcels: string; attribution: string } | null;
  /** Header "Blad" value; null hides it. */
  sheetLabel: string | null;
  /** Streets that are gone today (GeoJSON lines under /maps with `naam` and `reden`); null = no layer. */
  vanishedStreets: string | null;
}

const BOOKS: Record<string, Book> = {
  "1926": {
    id: "1926",
    year: 1926,
    title: "Adresboek 1926: Gemeente Groningen",
    description:
      "Doorzoek het Groninger adresboek van 1926 op naam, adres of beroep en bekijk op de kaart wie er honderd jaar geleden in elk huis woonde.",
    favicon: "/favicon.png",
    publishDate: "2026-05-04",
    startStem: "1769_19525-1926_0121", // first page of the Naamregister
    adminStartStem: "1769_19525-1926_0150",
    builtBeforeFilter: true,
    basemap: "dark_nolabels",
    mapAccent: "#e8b84c",
    vectorBase: null,
    sheetLabel: "A-Z",
    vanishedStreets: "/maps/verdwenen_straten_1926.geojson",
  },
  "1854": {
    id: "1854",
    year: 1854,
    title: "Adresboek 1854: Fabrijkanten, kooplieden en winkeliers te Groningen",
    description:
      "Doorzoek het Groninger adresboek van 1854 op naam, adres of beroep en bekijk fabrikanten, kooplieden en winkeliers op de kaart van toen.",
    favicon: "/favicon-1854.png",
    publishDate: "2026-11-12",
    startStem: "1769_19527-1854_0007", // first page of the register (Aannemers)
    adminStartStem: "1769_19527-1854_0007",
    builtBeforeFilter: false,
    basemap: "light_nolabels",
    // Not the oxblood of the theme: the plans of 1832 are drawn in red and pink. Prussian blue stands out.
    mapAccent: "#1b4f8a",
    // Cadastre of 1832, the nearest survey before 1854: HisGIS parcels as the vector base, the
    // scanned plans themselves on top (lib/historicMaps.ts). Houses are not traced: reading them
    // off the scans left too many out and the outlines ragged. The scans are those of the Groninger
    // Archieven (toegang 44).
    vectorBase: {
      parcels: "/maps/percelen_1832.geojson",
      attribution:
        'Plattegrond 1857 en minuutplans 1832: <a href="https://www.beeldbankgroningen.nl">Groninger Archieven</a> · percelen &copy; <a href="https://hisgis.nl">HisGIS</a> (ODbL)',
    },
    sheetLabel: null,
    vanishedStreets: null,
  },
};

export const BOOK: Book = BOOKS[process.env.NEXT_PUBLIC_BOOK ?? "1926"] ?? BOOKS["1926"];
