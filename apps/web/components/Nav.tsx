"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ThemeToggle } from "@/components/ThemeToggle";
import { LiveBadge } from "@/components/LiveBadge";

// Navigation minimaliste : 5 onglets essentiels en accès direct.
// Toutes les vues secondaires restent accessibles via ⌘K (CommandPalette) et URL directe.
const CORE_NAV: [string, string][] = [
  ["/dashboard", "Dashboard"],
  ["/positions", "Positions"],
  ["/screener", "Screener"],
  ["/risk", "Risque"],
  ["/journal", "Journal"],
];

const EXTRA_MOBILE: [string, string][] = [
  ["/analyse-portefeuille", "Analyser mon portefeuille"],
  ["/macro", "Macro"],
  ["/sentiment", "Sentiment & news"],
  ["/crypto", "Crypto"],
  ["/methode", "Méthode"],
];

const isActive = (href: string, path: string) =>
  href === "/" ? path === "/" : path.startsWith(href);

export function Nav() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [embed, setEmbed] = useState(false);

  useEffect(() => {
    setMounted(true);
    setEmbed(new URLSearchParams(window.location.search).get("embed") === "1");
  }, []);

  useEffect(() => { setOpen(false); }, [path]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    return () => { document.body.style.overflow = prev; window.removeEventListener("keydown", onKey); };
  }, [open]);

  if (embed) return null;

  const openPalette = () =>
    window.dispatchEvent(new KeyboardEvent("keydown", { key: "k", metaKey: true, ctrlKey: true }));

  const Brand = (
    <span className="font-semibold tracking-tight text-fg inline-flex items-center gap-2 shrink-0">
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <rect x="2" y="2" width="20" height="20" rx="6" stroke="var(--accent)" strokeWidth="1.8" />
        <polyline points="6,15 10,11 13,13 18,8" stroke="var(--accent2)" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span>Quant<span style={{ color: "var(--accent)" }}>Terminal</span></span>
    </span>
  );

  const navBar = (
    <nav className="sticky top-0 z-40 border-b border-border"
      style={{
        background: "color-mix(in srgb, var(--bg) 82%, transparent)",
        backdropFilter: "saturate(180%) blur(18px)",
        WebkitBackdropFilter: "saturate(180%) blur(18px)",
      }}>
      {/* Mobile */}
      <div className="flex md:hidden items-center gap-2 px-4 h-14">
        <Link href="/dashboard">{Brand}</Link>
        <span className="ml-auto" />
        <ThemeToggle />
        <button type="button" onClick={() => setOpen(true)} aria-label="Ouvrir le menu"
          className="grid place-items-center w-9 h-9 rounded-lg border border-border text-fg">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <line x1="4" y1="7" x2="20" y2="7" /><line x1="4" y1="12" x2="20" y2="12" /><line x1="4" y1="17" x2="20" y2="17" />
          </svg>
        </button>
      </div>

      {/* Desktop */}
      <div className="hidden md:flex max-w-6xl mx-auto px-5 h-14 items-center gap-1.5">
        <Link href="/dashboard" className="mr-4">{Brand}</Link>
        {CORE_NAV.map(([href, label]) => {
          const active = isActive(href, path);
          return (
            <Link key={href} href={href}
              className={`px-3 py-1.5 rounded-lg text-sm transition-colors border inline-flex items-center gap-1.5 ${
                active
                  ? "bg-surfaceAlt text-fg border-border2 font-medium"
                  : "text-muted hover:text-fg hover:bg-surfaceAlt border-transparent"
              }`}>
              {active && (
                <span className="inline-block w-1.5 h-1.5 rounded-full"
                  style={{ background: "var(--accent)", boxShadow: "0 0 8px var(--accent)" }} />
              )}
              {label}
            </Link>
          );
        })}
        <span className="ml-auto" />
        <LiveBadge />
        <button type="button" onClick={openPalette} title="Recherche rapide (⌘K)"
          className="text-[11px] text-muted2 hover:text-fg mono px-2 py-1 rounded-md border border-border transition-colors">
          ⌘K
        </button>
        <ThemeToggle />
      </div>
    </nav>
  );

  const drawer = (
    <div className="md:hidden fixed inset-0 z-[60]" role="dialog" aria-modal="true" aria-label="Navigation"
      onClick={() => setOpen(false)}>
      <div className="absolute inset-0" style={{ background: "rgba(0,0,0,.5)" }} />
      <div onClick={(e) => e.stopPropagation()}
        className="absolute top-0 right-0 h-full w-[82%] max-w-[320px] flex flex-col border-l border-border animate-slide-in-right"
        style={{ background: "var(--bg)", paddingTop: "env(safe-area-inset-top)" }}>
        <div className="flex items-center justify-between px-4 h-14 border-b border-border">
          {Brand}
          <button type="button" onClick={() => setOpen(false)} aria-label="Fermer le menu"
            className="w-9 h-9 grid place-items-center rounded-lg border border-border text-fg">×</button>
        </div>
        <div className="flex-1 overflow-y-auto p-3 space-y-4">
          <div className="space-y-1">
            {CORE_NAV.map(([href, label]) => (
              <Link key={href} href={href} onClick={() => setOpen(false)}
                className={`block px-3.5 py-2.5 rounded-lg text-sm border ${
                  isActive(href, path) ? "bg-surfaceAlt text-fg border-border2 font-medium" : "text-muted border-transparent"
                }`}>
                {label}
              </Link>
            ))}
          </div>
          <div className="pt-3 border-t border-border space-y-1">
            <div className="px-3 text-[11px] uppercase tracking-wider text-muted2 mb-1">Autres vues</div>
            {EXTRA_MOBILE.map(([href, label]) => (
              <Link key={href} href={href} onClick={() => setOpen(false)}
                className="block px-3.5 py-2 rounded-lg text-xs text-muted hover:text-fg">
                {label}
              </Link>
            ))}
          </div>
        </div>
        <div className="border-t border-border px-4 py-3 flex items-center justify-between">
          <LiveBadge />
        </div>
      </div>
    </div>
  );

  return (
    <>
      {navBar}
      {mounted && open && createPortal(drawer, document.body)}
    </>
  );
}
