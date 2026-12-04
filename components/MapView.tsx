"use client";

import { useEffect, useRef, useState } from "react";
import maplibregl, { type Map as MLMap, type StyleSpecification, type FilterSpecification, type ExpressionSpecification } from "maplibre-gl";
import { cogProtocol } from "@geomatico/maplibre-cog-protocol";
import "maplibre-gl/dist/maplibre-gl.css";

import { HISTORIC_MAPS } from "@/lib/historicMaps";
import { BOOK } from "@/lib/book";
import { resolvePublicAssetUrl } from "@/lib/publicAssetUrls";
import packageJson from "@/package.json";

const GRONINGEN_CENTER: [number, number] = [6.5665, 53.2194];
const MAP_POS_KEY = `grn${BOOK.id}-map-pos`;
const VANISHED_COLOR = "#e58a78"; // apart from the building accent of either book

// Keep only footprints whose BAG bouwjaar is <= 1926. `to-number` with a high
// fallback drops features with missing/null bouwjaar (they sort above 1926).
const ONLY_1926_FILTER: FilterSpecification = [
  "<=",
  ["to-number", ["get", "bouwjaar"], 99999],
  BOOK.year,
];

// Register the cog:// protocol exactly once per JS module load. Calling
// addProtocol twice for the same scheme throws in maplibre-gl, which would
// crash the second mount under React StrictMode and HMR.
let _cogProtocolRegistered = false;
function ensureCogProtocol() {
  if (_cogProtocolRegistered) return;
  try {
    maplibregl.addProtocol("cog", cogProtocol);
    _cogProtocolRegistered = true;
  } catch {
    // already registered in another module instance — fine.
    _cogProtocolRegistered = true;
  }
}

interface Props {
  buildingsVisible: boolean;
  only1926: boolean; // when true, show only buildings with bouwjaar <= 1926
  vanishedVisible: boolean;
  historicId: string | null; // id from HISTORIC_MAPS, or null = no overlay
  historicOpacity: number; // 0..1
  onBuildingClick: (pand_id: string) => void;
  focusPandId?: string | null;
}

export default function MapView({
  buildingsVisible,
  only1926,
  vanishedVisible,
  historicId,
  historicOpacity,
  onBuildingClick,
  focusPandId,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<MLMap | null>(null);
  const [ready, setReady] = useState(false);
  const vanishedPopupRef = useRef<maplibregl.Popup | null>(null);

  // Hover highlight: track hovered pand id via feature-state.
  const hoveredRef = useRef<string | null>(null);
  const focusedRef = useRef<string | null>(null);
  const buildingsDataRef = useRef<any>(null);

  // Initial map setup runs once.
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    // Register the cog:// protocol once per module load.
    ensureCogProtocol();

    const asset = (assetPath: string) =>
      new URL(
        resolvePublicAssetUrl({
          assetPath,
          cdnBaseUrl: process.env.NEXT_PUBLIC_MAPS_BASE_URL || process.env.NEXT_PUBLIC_STATIC_ASSETS_BASE_URL,
        }),
        window.location.origin
      ).href;
    const vb = BOOK.vectorBase;
    const style: StyleSpecification = {
      version: 8,
      glyphs: "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf",
      sources: vb
        ? {
            // The file keeps its name when it is replaced and /maps/ is cached for a day; the map's worker
            // fetch ignores a hard reload. The version in the URL makes every release fetch it fresh.
            parcels: { type: "geojson", data: `${asset(vb.parcels)}?v=${packageJson.version}`, attribution: vb.attribution },
          }
        : {
            // Carto watermarks keyless tiles ("API KEY REQUIRED"). The key is public by design
            // and referrer-restricted in the Carto basemaps dashboard (403 from other origins).
            carto: {
              type: "raster",
              tiles: [`https://basemaps.cartocdn.com/${BOOK.basemap}/{z}/{x}/{y}.png?key=cb1_3nss_1_48025c3c08804815b71b1d1f`],
              tileSize: 256,
              attribution:
                '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
            },
          },
      layers: vb
        ? [
            { id: "paper", type: "background", paint: { "background-color": "#f3ecdc" } },
            {
              id: "parcels",
              type: "fill",
              source: "parcels",
              paint: {
                "fill-color": [
                  "match", ["get", "laag"],
                  "straat", "#fffdf7",
                  "water", "#b5d0d6",
                  "vesting", "#d0d9ba",
                  "dijk", "#ddd7b4",
                  "groen", "#cfdeb2",
                  "land", "#ebe7cb",
                  "erf", "#efe6d2",
                  "#e5e0d4",
                ],
                "fill-outline-color": "#cfc4a8",
              },
            },
            // Churches and public buildings carry a `naam` in the parcel file. Hardly any has an entry in the
            // book, so without a colour of their own they vanish into the paper and the map loses its bearings.
            {
              id: "landmarks",
              type: "fill",
              source: "parcels",
              filter: ["has", "naam"],
              paint: { "fill-color": "#d9b3a6", "fill-outline-color": "#9c6558" },
            },
            {
              id: "landmark-labels",
              type: "symbol",
              source: "parcels",
              filter: ["has", "naam"],
              // Named churches from the overview on; the kinds of the cadastre ("kerk", "wachthuis") when zoomed in.
              minzoom: 14,
              layout: {
                "text-field": ["step", ["zoom"], ["case", ["==", ["get", "laag"], "gebouw"], ["get", "naam"], ""], 16, ["get", "naam"]],
                "text-font": ["Noto Sans Regular"],
                "text-size": 11,
                "text-max-width": 7,
              },
              paint: { "text-color": "#5c3a31", "text-halo-color": "#f3ecdc", "text-halo-width": 1.4 },
            },
          ]
        : [{ id: "carto-base", type: "raster", source: "carto" }],
    };

    const savedPos = (() => {
      try {
        const raw = sessionStorage.getItem(MAP_POS_KEY);
        return raw ? (JSON.parse(raw) as { center: [number, number]; zoom: number }) : null;
      } catch { return null; }
    })();

    const map = new maplibregl.Map({
      container: containerRef.current,
      style,
      center: savedPos?.center ?? GRONINGEN_CENTER,
      zoom: savedPos?.zoom ?? 13,
    });
    mapRef.current = map;

    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

    const ro = new ResizeObserver(() => map.resize());
    ro.observe(containerRef.current);

    map.on("moveend", () => {
      const c = map.getCenter();
      try {
        sessionStorage.setItem(MAP_POS_KEY, JSON.stringify({ center: [c.lng, c.lat], zoom: map.getZoom() }));
      } catch { /* quota exceeded or private browsing — silently ignore */ }
    });

    map.on("load", async () => {
      // Buildings: GeoJSON with a `pand_id` and `entry_count` per feature.
      // ?v=: browsers still hold the list of older releases (cached a day); a new URL drops it.
      const res = await fetch(`/api/buildings?v=${packageJson.version}`);
      const data = await res.json();
      buildingsDataRef.current = data;
      map.addSource("buildings", { type: "geojson", data, promoteId: "pand_id" });

      // Subtle amber outline so the user knows which footprints are clickable.
      // Over a scanned map the outlines compete with the drawing's own ink: heavier there.
      const onScan = !!BOOK.vectorBase;
      const active: ExpressionSpecification = ["any", ["boolean", ["feature-state", "hover"], false], ["boolean", ["feature-state", "focus"], false]];
      map.addLayer({
        id: "buildings-line",
        type: "line",
        source: "buildings",
        paint: {
          "line-color": BOOK.mapAccent,
          // On a scanned map: hairlines on the city overview (a yard is a few pixels there), heavier when zoomed in.
          "line-width": onScan
            ? ["interpolate", ["linear"], ["zoom"], 14, ["case", active, 2.0, 0.3], 17, ["case", active, 3.0, 1.4]]
            : ["case", active, 2.0, 0.6],
          "line-opacity": [
            "case",
            ["any", ["boolean", ["feature-state", "hover"], false], ["boolean", ["feature-state", "focus"], false]],
            1.0,
            onScan ? 0.95 : 0.55,
          ],
        },
      });

      // Tinted fill for has-records buildings, plus invisible-but-clickable
      // fill on top so the click target is the full polygon.
      map.addLayer({
        id: "buildings-fill",
        type: "fill",
        source: "buildings",
        paint: {
          "fill-color": BOOK.mapAccent,
          "fill-opacity": [
            "case",
            ["any", ["boolean", ["feature-state", "hover"], false], ["boolean", ["feature-state", "focus"], false]],
            onScan ? 0.45 : 0.32,
            onScan ? 0.16 : 0.14,
          ],
        },
      });

      // Click → ask parent to open BuildingPanel.
      map.on("click", "buildings-fill", (e) => {
        const f = e.features?.[0];
        const pid = f?.properties?.pand_id;
        if (typeof pid === "string") onBuildingClick(pid);
      });

      // Hover state.
      map.on("mousemove", "buildings-fill", (e) => {
        map.getCanvas().style.cursor = "pointer";
        const f = e.features?.[0];
        const pid = f?.properties?.pand_id;
        if (typeof pid !== "string") return;
        if (hoveredRef.current && hoveredRef.current !== pid) {
          map.setFeatureState(
            { source: "buildings", id: hoveredRef.current },
            { hover: false },
          );
        }
        hoveredRef.current = pid;
        map.setFeatureState({ source: "buildings", id: pid }, { hover: true });
      });
      map.on("mouseleave", "buildings-fill", () => {
        map.getCanvas().style.cursor = "";
        if (hoveredRef.current) {
          map.setFeatureState(
            { source: "buildings", id: hoveredRef.current },
            { hover: false },
          );
          hoveredRef.current = null;
        }
      });

      // Streets of the book that are gone today, traced by hand over the period map.
      // Optional layer: the map works without it.
      if (BOOK.vanishedStreets) {
        try {
          const r = await fetch(`${asset(BOOK.vanishedStreets)}?v=${packageJson.version}`);
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          map.addSource("vanished", { type: "geojson", data: await r.json() });
          map.addLayer({ id: "vanished-line", type: "line", source: "vanished",
            paint: { "line-color": VANISHED_COLOR, "line-width": 2.5, "line-dasharray": [2, 1.5] } });
          map.addLayer({ id: "vanished-label", type: "symbol", source: "vanished", minzoom: 15,
            layout: { "symbol-placement": "line-center", "text-field": ["get", "naam"], "text-font": ["Noto Sans Regular"], "text-size": 11, "text-offset": [0, -0.9] },
            paint: { "text-color": VANISHED_COLOR, "text-halo-color": "#1a1a1a", "text-halo-width": 1.4 } });
          // A dashed 2.5 px line is hard to hit: a wide transparent line takes the pointer.
          map.addLayer({ id: "vanished-hit", type: "line", source: "vanished",
            paint: { "line-color": VANISHED_COLOR, "line-width": 14, "line-opacity": 0 } });
          map.on("mouseenter", "vanished-hit", () => { map.getCanvas().style.cursor = "pointer"; });
          map.on("mouseleave", "vanished-hit", () => { map.getCanvas().style.cursor = ""; });
          map.on("click", "vanished-hit", (e) => {
            const p = e.features?.[0]?.properties;
            if (!p) return;
            // DOM nodes, not setHTML: the texts come from a data file.
            const box = document.createElement("div");
            const name = document.createElement("strong");
            name.textContent = String(p.naam);
            box.append(name);
            if (p.reden) {
              const why = document.createElement("p");
              why.textContent = String(p.reden);
              box.append(why);
            }
            vanishedPopupRef.current?.remove();
            vanishedPopupRef.current = new maplibregl.Popup({ className: "vanished-popup", maxWidth: "260px" }).setLngLat(e.lngLat).setDOMContent(box).addTo(map);
          });
        } catch (err) { console.warn("vanished streets layer skipped:", err); }
      }

      setReady(true);
    });

    return () => {
      ro.disconnect();
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Respond to focusPandId changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;

    if (focusedRef.current) {
      map.setFeatureState(
        { source: "buildings", id: focusedRef.current },
        { focus: false },
      );
    }
    focusedRef.current = focusPandId ?? null;
    if (focusPandId) {
      map.setFeatureState(
        { source: "buildings", id: focusPandId },
        { focus: true },
      );

      const feat = buildingsDataRef.current?.features.find(
        (f: any) => f.properties.pand_id === focusPandId
      );
      if (feat) {
        const bounds = new maplibregl.LngLatBounds();
        const geom = feat.geometry;
        if (geom.type === "Polygon") {
          geom.coordinates[0].forEach((c: any) => bounds.extend(c));
        } else if (geom.type === "MultiPolygon") {
          geom.coordinates.forEach((poly: any) =>
            poly[0].forEach((c: any) => bounds.extend(c))
          );
        }
        map.fitBounds(bounds, { padding: 100, maxZoom: 19, duration: 1000 });
      }
    }
  }, [focusPandId, ready]);

  // Vanished streets toggle. The layers exist once `ready` is set (added before it in the load handler).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    if (!vanishedVisible) vanishedPopupRef.current?.remove();
    for (const id of ["vanished-line", "vanished-label", "vanished-hit"]) {
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", vanishedVisible ? "visible" : "none");
    }
  }, [vanishedVisible, ready]);

  // Respond to building visibility toggle.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const v = buildingsVisible ? "visible" : "none";
    for (const id of ["buildings-fill", "buildings-line"]) {
      if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", v);
    }
  }, [buildingsVisible, ready]);

  // Apply / clear the "only buildings ≤ 1926" filter on both building layers.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const filter = only1926 ? ONLY_1926_FILTER : null;
    for (const id of ["buildings-fill", "buildings-line"]) {
      if (map.getLayer(id)) map.setFilter(id, filter);
    }
  }, [only1926, ready]);

  // Swap historic layer when selection changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;

    // Remove any previously added historic source/layer (a map has one raster, or two: see `over`).
    for (const m of HISTORIC_MAPS) {
      for (const i of [0, 1]) {
        if (map.getLayer(`historic-${m.id}-${i}`)) map.removeLayer(`historic-${m.id}-${i}`);
        if (map.getSource(`historic-${m.id}-${i}-src`)) map.removeSource(`historic-${m.id}-${i}-src`);
      }
      if (map.getLayer(`historic-${m.id}-mask`)) map.removeLayer(`historic-${m.id}-mask`);
      if (map.getSource(`historic-${m.id}-mask-src`)) map.removeSource(`historic-${m.id}-mask-src`);
    }

    if (!historicId) return;
    const conf = HISTORIC_MAPS.find((m) => m.id === historicId);
    if (!conf) return;

    // Insert under buildings-line so building outlines stay on top.
    // Fallback to undefined (top of stack) if buildings-line isn't ready.
    const beforeId = map.getLayer("buildings-line") ? "buildings-line" : undefined;
    [conf, conf.over].forEach((raster, i) => {
      if (!raster) return;
      const assetUrl = resolvePublicAssetUrl({
        assetPath: raster.url,
        cdnBaseUrl:
          process.env.NEXT_PUBLIC_MAPS_BASE_URL ||
          process.env.NEXT_PUBLIC_STATIC_ASSETS_BASE_URL,
      });
      const fullUrl = new URL(assetUrl, window.location.origin).href;

      map.addSource(`historic-${conf.id}-${i}-src`, {
        type: "raster",
        // Using tiles array with {z}/{x}/{y} is often more reliable for custom protocols.
        // Reverting to 256 as the geomatico protocol handler is hardcoded to this size.
        // An XYZ template: URL() escaped its braces, put them back.
        tiles: [raster.xyz ? decodeURI(fullUrl) : `cog://${fullUrl}/{z}/{x}/{y}`],
        tileSize: 256,
        bounds: raster.bbox,
        ...(raster.attribution ? { attribution: raster.attribution } : {}),
        ...raster.xyz,
      });
      map.addLayer(
        {
          id: `historic-${conf.id}-${i}`,
          type: "raster",
          source: `historic-${conf.id}-${i}-src`,
          ...(raster.show ? { minzoom: raster.show[0], maxzoom: raster.show[1] } : {}),
          paint: { "raster-opacity": historicOpacity },
        },
        beforeId
      );
    });

    if (conf.clip) {
      // World with the bbox cut out, in the paper colour of the base style.
      const [w, s, e, n] = conf.bbox;
      map.addSource(`historic-${conf.id}-mask-src`, {
        type: "geojson",
        data: {
          type: "Feature",
          properties: {},
          geometry: {
            type: "Polygon",
            coordinates: [
              [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]],
              [[w, s], [w, n], [e, n], [e, s], [w, s]],
            ],
          },
        },
      });
      map.addLayer(
        { id: `historic-${conf.id}-mask`, type: "fill", source: `historic-${conf.id}-mask-src`, paint: { "fill-color": "#f3ecdc" } },
        beforeId
      );
    }
  }, [historicId, ready]);

  // Update opacity without re-adding the layer.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !historicId) return;
    for (const i of [0, 1]) {
      const layerId = `historic-${historicId}-${i}`;
      if (map.getLayer(layerId)) map.setPaintProperty(layerId, "raster-opacity", historicOpacity);
    }
  }, [historicOpacity, historicId, ready]);

  return (
    <div className="absolute inset-0">
      <div ref={containerRef} style={{ width: "100%", height: "100%" }} />
    </div>
  );
}
