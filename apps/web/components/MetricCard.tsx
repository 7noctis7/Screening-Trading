"use client";
import { useEffect, useRef, useState } from "react";

// Carte KPI avec compteur animé (count-up) sur la partie numérique, préfixe/suffixe préservés.
// `delta` = variation vs période précédente, rendue DISCRÈTE (gris, signe seul, pas de flèche criarde).
// Respecte prefers-reduced-motion (affichage direct). tone = couleur sémantique P&L UNIQUEMENT.
// `explication` = une phrase en langage courant sous le chiffre (cf. lib/plain.ts). Un nombre
// seul ne dit rien à qui n'a pas fait de finance : « Sharpe 1,32 » devient « bon rapport entre
// le gain et les secousses ». `terme` garde le mot technique visible pour qui le connaît.
export function MetricCard({ label, value, tone, hero, delta, explication, terme }:
  { label: string; value: string; tone?: "pos" | "neg"; hero?: boolean; delta?: string;
    explication?: string; terme?: string }) {
  const color = tone === "pos" ? "text-pos" : tone === "neg" ? "text-neg" : "text-fg";
  const display = useCountUp(value);
  return (
    <div className={`card ${hero ? "p-5" : "p-4"}`}>
      <div className="text-muted text-[11px] uppercase tracking-[0.08em]">
        {label}
        {terme && <span className="ml-1 normal-case tracking-normal opacity-60">({terme})</span>}
      </div>
      <div className={`mono mt-1 ${color} ${hero ? "text-3xl md:text-4xl font-semibold tracking-tight" : "text-2xl"}`}>
        {display}
      </div>
      {explication && (
        <div className="text-[11.5px] leading-snug mt-1.5" style={{ color: "var(--muted)" }}>
          {explication}
        </div>
      )}
      {delta != null && (
        <div className="mono text-[11px] text-muted2 mt-0.5" title="Variation vs période précédente de même durée">
          {delta} <span className="not-italic">vs N−1</span>
        </div>
      )}
    </div>
  );
}

// Anime de l'ANCIENNE valeur vers la NOUVELLE (évite le saut à 0 à chaque refresh 15 s)
// et préserve les séparateurs de milliers (« 92 798 $ ») ainsi que le préfixe/suffixe.
function useCountUp(value: string, dur = 480): string {
  const [out, setOut] = useState(value);
  const prevRef = useRef<number | null>(null);
  const raf = useRef(0);
  useEffect(() => {
    const m = value.match(/-?\d[\d\s\u00a0\u202f]*(?:[.,]\d+)?/);
    const reduced = typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!m || reduced) { setOut(value); return; }
    const matched = m[0];
    const hasSpace = /[\s\u00a0\u202f]/.test(matched);
    const hasComma = matched.includes(",");
    const cleaned = matched.replace(/[\s\u00a0\u202f]/g, "").replace(",", ".");
    const target = parseFloat(cleaned);
    if (!Number.isFinite(target)) { setOut(value); return; }
    const decimals = (cleaned.split(".")[1] || "").length;
    const pre = value.slice(0, m.index), post = value.slice((m.index ?? 0) + matched.length);
    const from = prevRef.current ?? 0;
    prevRef.current = target;
    if (Math.abs(target - from) < 1e-9) { setOut(value); return; }
    const fmt = (n: number) => {
      if (hasSpace) {
        return n.toLocaleString("fr-FR", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
      }
      const s = n.toFixed(decimals);
      return hasComma ? s.replace(".", ",") : s;
    };
    const t0 = performance.now();
    const tick = (now: number) => {
      const k = Math.min(1, (now - t0) / dur);
      const e = 1 - Math.pow(1 - k, 3);
      setOut(`${pre}${fmt(from + (target - from) * e)}${post}`);
      if (k < 1) raf.current = requestAnimationFrame(tick);
      else setOut(value);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, [value, dur]);
  return out;
}
