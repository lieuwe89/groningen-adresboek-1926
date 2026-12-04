"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import dynamic from "next/dynamic";
import BuildingPanel from "./BuildingPanel";
import { HISTORIC_MAPS } from "@/lib/historicMaps";
import { BOOK } from "@/lib/book";
import { useSelection } from "@/lib/SelectionContext";
import { useTranslations, useLocale } from 'next-intl';
import { isPhone } from "@/lib/isPhone";

const MapView = dynamic(() => import("./MapView"), { ssr: false });

interface Props {
  searchOpen: boolean;
  scanOpen: boolean;
  onOpenSearch: () => void;
  onOpenScan: () => void;
  focusPandId: string | null;
}

export default function MapPanel({ searchOpen, scanOpen, onOpenSearch, onOpenScan, focusPandId }: Props) {
  const [buildingsOn, setBuildingsOn] = useState(true);
  const [only1926, setOnly1926] = useState(false);
  const [vanishedOn, setVanishedOn] = useState(true);
  const defaultMap = HISTORIC_MAPS.find((m) => m.default);
  const [historicId, setHistoricId] = useState<string | null>(defaultMap?.id ?? null);
  // A default layer is the base map itself: fully opaque. An overlay starts slightly see-through.
  const [historicOpacity, setHistoricOpacity] = useState(defaultMap ? 1 : 0.85);
  const [activePand, setActivePand] = useState<string | null>(null);
  const { layersOpen: layersExpanded, setLayersOpen: setLayersExpanded, tourActive } = useSelection();
  const router = useRouter();
  const locale = useLocale();
  const t = useTranslations('Map');

  // An open card follows the selected person; no building (null) closes it.
  useEffect(() => {
    setActivePand((open) => (open ? focusPandId : open));
  }, [focusPandId]);

  return (
    <section id="tour-map" className="relative flex-1 min-w-0 overflow-hidden bg-bp-blue max-md:isolate">
      <MapView
        buildingsVisible={buildingsOn}
        only1926={only1926}
        vanishedVisible={vanishedOn}
        historicId={historicId}
        historicOpacity={historicOpacity}
        onBuildingClick={setActivePand}
        focusPandId={focusPandId}
      />

      {activePand && (
        <BuildingPanel
          pandId={activePand}
          onClose={() => setActivePand(null)}
          onSelectEntry={(stem, stableId) => {
            const params = new URLSearchParams({ entry: stableId });
            router.push(`/${locale}/page/${stem}?${params.toString()}`);
            if (isPhone()) onOpenScan(); // the scan panel covers the map there; wider screens keep it as it was
          }}
        />
      )}

      {/* "Zoeken" floating button — visible only when search panel closed */}
      <button
        id="tour-search"
        onClick={onOpenSearch}
        className="absolute flex items-center gap-[6px] uppercase font-bold transition-opacity max-md:hidden"
        style={{
          top: 14,
          left: 14,
          fontSize: 9,
          letterSpacing: "0.18em",
          padding: "7px 10px",
          border: "1px solid color-mix(in srgb, var(--color-bp-amber) 53%, transparent)",
          background: "color-mix(in srgb, var(--color-bp-blue) 93%, transparent)",
          color: "var(--color-bp-amber)",
          opacity: searchOpen ? 0 : 1,
          pointerEvents: searchOpen ? "none" : "auto",
          transition: "opacity 320ms cubic-bezier(0.25, 0.46, 0.45, 0.94)",
        }}
      >
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="var(--color-bp-amber)" strokeWidth="2">
          <circle cx="11" cy="11" r="7" />
          <path d="m20 20-3.5-3.5" />
        </svg>
        {t('search')}
      </button>

      {/* "Scan" floating button — visible only when scan panel closed and no building popup */}
      <button
        id="tour-scan"
        onClick={onOpenScan}
        className="absolute flex items-center gap-[6px] uppercase font-bold transition-opacity max-md:hidden"
        style={{
          top: 84,
          right: 14,
          fontSize: 9,
          letterSpacing: "0.18em",
          padding: "7px 10px",
          border: "1px solid color-mix(in srgb, var(--color-bp-amber) 53%, transparent)",
          background: "color-mix(in srgb, var(--color-bp-blue) 93%, transparent)",
          color: "var(--color-bp-amber)",
          opacity: scanOpen || activePand ? 0 : 1,
          pointerEvents: scanOpen || activePand ? "none" : "auto",
          transition: "opacity 320ms cubic-bezier(0.25, 0.46, 0.45, 0.94)",
        }}
      >
        {t('scan')}
        <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="var(--color-bp-amber)" strokeWidth="2">
          <rect x="4" y="3" width="16" height="18" rx="1" />
          <path d="M8 8h8M8 12h8M8 16h5" />
        </svg>
      </button>

      {/* Layers panel (left side) */}
      <div
        id="tour-layers-panel"
        className="absolute flex flex-col gap-[1px] max-md:[zoom:1.3] max-md:!bottom-[52px]" // phones: clear of the map attribution
        style={{
          left: 14,
          bottom: 14,
          width: 260,
          transition: "transform 200ms ease",
        }}
        onMouseEnter={() => setLayersExpanded(true)}
        onMouseLeave={() => {
          if (!tourActive) setLayersExpanded(false);
        }}
      >
        <button
          id="tour-layers"
          onClick={() => setLayersExpanded(!layersExpanded)}
          className="flex items-center justify-between px-[10px] py-[8px] uppercase w-full group"
          style={{
            border: "1px solid color-mix(in srgb, var(--color-bp-ink) 33%, transparent)",
            background: "color-mix(in srgb, var(--color-bp-blue-panel) 93%, transparent)",
            color: "var(--color-bp-amber)",
            fontSize: 9.5,
            letterSpacing: "0.22em",
            fontWeight: 800,
            cursor: "pointer",
          }}
        >
          <span>{t('layers')}</span>
          <svg
            width="10"
            height="10"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="3"
            style={{
              transition: "transform 200ms",
              transform: layersExpanded ? "rotate(180deg)" : "rotate(0deg)",
            }}
          >
            <polyline points="18 15 12 9 6 15" />
          </svg>
        </button>

        {/* Collapsible area */}
        <div
          className="flex flex-col gap-[1px] transition-all duration-300 ease-in-out overflow-hidden"
          style={{
            maxHeight: layersExpanded ? 500 : 0,
            opacity: layersExpanded ? 1 : 0,
            pointerEvents: layersExpanded ? "auto" : "none",
          }}
        >
          <LayerRow
            label={t('modern')}
            on={historicId === null}
            onChange={() => setHistoricId(null)}
            radio
          />
          {HISTORIC_MAPS.map((m) => (
            <LayerRow
              key={m.id}
              label={m.label}
              on={historicId === m.id}
              onChange={() => setHistoricId(m.id)}
              radio
            />
          ))}

          {historicId && (
            <div
              className="flex items-center gap-[10px]"
              style={{
                padding: "8px 12px",
                border: "1px solid color-mix(in srgb, var(--color-bp-ink) 27%, transparent)",
                background: "color-mix(in srgb, var(--color-bp-blue-panel) 94%, transparent)",
                fontSize: 8.5,
                letterSpacing: "0.1em",
                color: "var(--color-bp-ink)",
              }}
            >
              <span className="uppercase" style={{ minWidth: 84, fontWeight: 700 }}>{t('opacity')}</span>
              <input
                type="range"
                min={0}
                max={100}
                value={Math.round(historicOpacity * 100)}
                onChange={(e) => setHistoricOpacity(Number(e.target.value) / 100)}
                style={{
                  flex: 1,
                  height: 2,
                  accentColor: "var(--color-bp-amber)",
                  cursor: "pointer",
                  margin: "0 4px",
                }}
                aria-label="Transparantie historische kaart"
              />
              <span style={{ minWidth: 32, textAlign: "right" }}>
                {Math.round(historicOpacity * 100)}%
              </span>
            </div>
          )}

          <LayerRow label={t('buildings')} on={buildingsOn} onChange={setBuildingsOn} />
          {buildingsOn && BOOK.builtBeforeFilter && (
            <LayerRow label={t('only1926')} on={only1926} onChange={setOnly1926} />
          )}
          {BOOK.vanishedStreets && (
            <LayerRow label={t('vanishedStreets')} on={vanishedOn} onChange={setVanishedOn} />
          )}
        </div>
      </div>
    </section>
  );
}

function LayerRow({
  label,
  on,
  onChange,
  radio = false,
}: {
  label: string;
  on: boolean;
  onChange: (v: boolean) => void;
  radio?: boolean;
}) {
  return (
    <button
      type="button"
      className="flex items-center gap-[8px] uppercase text-left"
      style={{
        fontSize: 9,
        letterSpacing: "0.14em",
        fontWeight: on ? 700 : 600,
        padding: "6px 10px",
        border: on ? "1px solid color-mix(in srgb, var(--color-bp-amber) 47%, transparent)" : "1px solid color-mix(in srgb, var(--color-bp-ink) 27%, transparent)",
        background: on ? "color-mix(in srgb, var(--color-bp-amber) 10%, transparent)" : "color-mix(in srgb, var(--color-bp-blue-panel) 94%, transparent)",
        color: on ? "var(--color-bp-ink-bright)" : "var(--color-bp-ink-dim)",
        cursor: "pointer",
      }}
      onClick={() => onChange(!on)}
    >
      <span
        style={{
          width: 9,
          height: 9,
          border: "1px solid color-mix(in srgb, var(--color-bp-amber) 60%, transparent)",
          background: on ? "var(--color-bp-amber)" : "transparent",
          borderRadius: radio ? "50%" : 0,
        }}
      />
      <span style={{ flex: 1 }}>{label}</span>
    </button>
  );
}
