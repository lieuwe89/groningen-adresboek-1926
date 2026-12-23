"use client";

import { BOOK } from "@/lib/book";
import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import SectionJump from "./SectionJump";
import FeedbackButton from "./FeedbackButton";
import { useTranslations, useLocale } from 'next-intl';
import { useIsAdminRoute } from "@/lib/AdminContext";
import { buildPageModeHref } from "@/lib/entryRouteTargets";

interface HeaderProps {
  activeIdx?: number;
  currentSearch?: string;
}

export default function Header({ activeIdx = -1, currentSearch = "" }: HeaderProps) {
  const t = useTranslations('Header');
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname() || "";

  const stemMatch = pathname.match(/page\/([^/]+)/);
  const stem = stemMatch?.[1];
  const isAdmin = useIsAdminRoute();
  // isInfo still derived from pathname (info layout doesn't use AppShell)
  const [isInfo, setIsInfo] = useState(pathname.includes('info'));

  useEffect(() => {
    setIsInfo(window.location.pathname.includes('info'));
  }, [pathname]);

  const switchLocale = (newLocale: string) => {
    if (newLocale === locale) return;
    const newPathname = pathname.replace(`/${locale}`, `/${newLocale}`);
    const query = currentSearch ? `?${currentSearch}` : "";
    router.push(`${newPathname}${query}`);
  };

  const adminHref = buildPageModeHref({
    locale,
    mode: isAdmin ? "public" : "admin",
    stem,
    activeIdx,
    currentSearch,
  });

  const handleAdminClick = () => {
    router.push(adminHref);
  };

  const adminButtonStyle = {
    fontSize: 9,
    letterSpacing: "0.18em",
    border: isAdmin ? "1px solid var(--color-bp-amber)" : "1px solid color-mix(in srgb, var(--color-bp-ink-dim) 53%, transparent)",
    color: isAdmin ? "var(--color-bp-blue)" : "var(--color-bp-amber)",
    background: isAdmin ? "var(--color-bp-amber)" : "transparent",
    padding: "3px 9px",
  };

  return (
    // Phones: two rows (title + language, section + info). Both wrappers dissolve (`contents`) so `order` can regroup their children.
    <header
      className="relative flex items-end justify-between border-b border-bp-ink/55 px-[22px] pt-[10px] pb-[8px] max-md:[zoom:1.3] max-md:flex-wrap max-md:items-center max-md:gap-x-[10px] max-md:gap-y-[6px] max-md:px-[10px] max-md:py-[6px] max-md:!min-h-0"
      style={{ minHeight: 68 }}
    >
      <div className="flex flex-col gap-[3px] max-md:contents">
        <div
          className="text-bp-ink-dim font-semibold uppercase max-md:hidden"
          style={{ fontSize: 8.5, letterSpacing: "0.22em" }}
        >
          {t('subtitle')}
        </div>
        <h1
          className="text-bp-amber font-bold uppercase max-md:order-1 max-md:flex-1 max-md:basis-[55%] max-md:!tracking-[0.16em]"
          style={{ fontSize: 15, letterSpacing: "0.28em" }}
        >
          {t('title')}
        </h1>
        <div
          className="text-bp-ink-bright uppercase max-md:hidden"
          style={{ fontSize: 8.5, letterSpacing: "0.18em" }}
        >
          {t('description')}
        </div>
        <div className="flex gap-[20px] mt-[5px] items-end max-md:order-3 max-md:mt-0 max-md:flex-1 max-md:basis-[38%] max-md:min-w-0">
          <SectionJump currentStem={stem} isInfo={isInfo} />
          {BOOK.sheetLabel && <Meta label={t('labelSheet')} value={BOOK.sheetLabel} className="max-md:hidden" />}
        </div>
      </div>
      <div className="flex items-center gap-[14px] max-md:contents">
        <InfoBtn 
          label={t('info')}
          active={isInfo} 
          onClick={() => {
            const currentPath = typeof window !== 'undefined' ? window.location.pathname : pathname;
            const reallyIsInfo = isInfo || currentPath.includes('info');
            if (reallyIsInfo) {
              window.location.href = `/${locale}`;
            } else {
              router.push(`/${locale}/info`);
            }
          }}
        />
        <FeedbackButton />
        <div className="flex gap-[2px] max-md:order-2">
          <button 
            onClick={() => switchLocale('nl')}
            className={`px-[7px] py-[3px] max-md:px-[10px] max-md:py-[7px] uppercase font-bold border transition-colors text-[9px] tracking-[0.18em] ${
              locale === 'nl' 
                ? "text-bp-amber border-bp-amber/60 cursor-default" 
                : "text-bp-ink-dim border-bp-ink-dim/20 hover:text-bp-amber hover:border-bp-amber/40"
            }`}
          >
            NL
          </button>
          <button 
            onClick={() => switchLocale('en')}
            className={`px-[7px] py-[3px] max-md:px-[10px] max-md:py-[7px] uppercase font-bold border transition-colors text-[9px] tracking-[0.18em] ${
              locale === 'en' 
                ? "text-bp-amber border-bp-amber/60 cursor-default" 
                : "text-bp-ink-dim border-bp-ink-dim/20 hover:text-bp-amber hover:border-bp-amber/40"
            }`}
          >
            EN
          </button>
        </div>
        {isAdmin && (
          <Link
            href={`/${locale}/admin/stats`}
            prefetch={false}
            className="uppercase font-bold transition-colors hover:bg-bp-amber/15 max-md:order-5"
            style={{
              fontSize: 9,
              letterSpacing: "0.18em",
              border: "1px solid color-mix(in srgb, var(--color-bp-ink-dim) 53%, transparent)",
              color: "var(--color-bp-amber)",
              background: "transparent",
              padding: "3px 9px",
            }}
          >
            {t('stats')}
          </Link>
        )}
        {isAdmin && (
          <Link
            href={`/${locale}/admin/tips`}
            prefetch={false}
            className="uppercase font-bold transition-colors hover:bg-bp-amber/15 max-md:order-5"
            style={{
              fontSize: 9,
              letterSpacing: "0.18em",
              border: "1px solid color-mix(in srgb, var(--color-bp-ink-dim) 53%, transparent)",
              color: "var(--color-bp-amber)",
              background: "transparent",
              padding: "3px 9px",
            }}
          >
            Tips
          </Link>
        )}
        {isAdmin ? (
          <Link
            href={adminHref}
            prefetch={false}
            className="uppercase font-bold transition-colors hover:bg-bp-amber/15 max-md:order-5"
            style={adminButtonStyle}
          >
            {t('public')}
          </Link>
        ) : (
          <button
            type="button"
            onClick={handleAdminClick}
            className="uppercase font-bold transition-colors hover:bg-bp-amber/15 max-md:hidden"
            style={adminButtonStyle}
          >
            {t('admin')}
          </button>
        )}
        <div
          className="text-bp-ink-dim max-md:hidden"
          style={{ fontSize: 7.5, letterSpacing: "0.14em" }}
        >
          53°13′N · 6°34′E
        </div>
      </div>
    </header>
  );
}

function Meta({ label, value, className = "" }: { label: string; value: string; className?: string }) {
  return (
    <div className={`flex flex-col gap-[1px] ${className}`}>
      <span
        className="text-bp-ink-dim uppercase"
        style={{ fontSize: 7.5, letterSpacing: "0.18em", fontWeight: 600 }}
      >
        {label}
      </span>
      <span
        className="text-bp-ink-bright"
        style={{ fontSize: 8.5, letterSpacing: "0.08em" }}
      >
        {value}
      </span>
    </div>
  );
}

function InfoBtn({ label, active, onClick }: { label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      id="tour-info"
      onClick={onClick}
      aria-label={label}
      className="flex items-center gap-[5px] uppercase font-bold transition-colors hover:bg-bp-amber/15 max-md:order-4 max-md:!py-[7px]"
      style={{
        fontSize: 9,
        letterSpacing: "0.18em",
        border: active ? "1px solid var(--color-bp-amber) !important" : "1px solid color-mix(in srgb, var(--color-bp-ink-dim) 53%, transparent)",
        color: active ? "var(--color-bp-blue) !important" : "var(--color-bp-amber)",
        background: active ? "var(--color-bp-amber) !important" : "transparent",
        padding: "3px 9px",
      }}
    >
      <svg width="9" height="9" className="max-md:w-[13px] max-md:h-[13px]" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
        <circle cx="12" cy="12" r="10" />
        <line x1="12" y1="8" x2="12" y2="8.5" strokeLinecap="round" />
        <line x1="12" y1="11" x2="12" y2="16" strokeLinecap="round" />
      </svg>
      {/* Phones: icon only, so the tip button fits on the same row. */}
      <span className="max-md:hidden">{label}</span>
    </button>
  );
}
