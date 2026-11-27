"use client";
import { useEffect } from "react";
import Link from "next/link";
import { TechnicalChart } from "@/components/TechnicalChart";

const usd = (x?: number | null) =>
  x == null ? "—" : `${Number(x).toLocaleString("fr-FR", { maximumFractionDigits: 2 })} $`;
const pct = (x?: number | null) => (x == null ? "—" : `${(x * 100).toFixed(1)} %`);

export function TickerDrawer({
  symbol,
  row,
  bars,
  markers,
  onClose,
}: {
  symbol: string | null;
  row?: any;
  bars?: any[];
  markers?: any[];
  onClose: () => void;
}) {
  useEffect(() => {
    if (!symbol) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [symbol, onClose]);

  if (!symbol) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end"
      style={{ background: "rgba(0,0,0,.45)" }}
      onClick={onClose}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={`Fiche rapide ${symbol}`}
        onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-[680px] border-l border-border flex flex-col overflow-y-auto animate-slide-in-right"
        style={{ background: "var(--bg)" }}
      >
        <header className="p-4 border-b border-border flex items-center justify-between gap-3 sticky top-0 z-10"
          style={{ background: "var(--bg)" }}>
          <div>
            <h2 className="text-lg font-semibold mono tracking-tight">{symbol}</h2>
            <p className="text-xs text-muted">
              {row?.broker ? `${row.broker}` : "Aperçu technique"}
              {row?.sector ? ` · ${row.sector}` : ""}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Link
              href={`/fiche?sym=${encodeURIComponent(symbol)}`}
              className="text-xs px-2.5 py-1.5 rounded-md border border-border hover:bg-surfaceAlt transition-colors"
            >
              Fiche 360° →
            </Link>
            <button
              type="button"
              onClick={onClose}
              aria-label="Fermer"
              className="w-8 h-8 grid place-items-center rounded-md border border-border text-muted hover:text-fg"
            >
              ×
            </button>
          </div>
        </header>

        <div className="p-4 space-y-4">
          {row && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
              <div className="card p-3">
                <div className="text-muted">Détenu</div>
                <div className="mono text-sm font-semibold mt-0.5">{usd(row.value)}</div>
                <div className="text-muted2 mono">{pct(row.wReal)}</div>
              </div>
              <div className="card p-3">
                <div className="text-muted">Cible modèle</div>
                <div className="mono text-sm font-semibold mt-0.5">{usd(row.notionnel)}</div>
                <div className="text-muted2 mono">{pct(row.wTarget)}</div>
              </div>
              <div className="card p-3">
                <div className="text-muted">P&L latent</div>
                <div
                  className="mono text-sm font-semibold mt-0.5"
                  style={{ color: (row.pnl ?? 0) >= 0 ? "var(--pos)" : "var(--neg)" }}
                >
                  {usd(row.pnl)}
                </div>
                <div className="text-muted2 mono">{pct(row.pnlPct)}</div>
              </div>
              <div className="card p-3">
                <div className="text-muted">Extension</div>
                <div className="mono text-sm font-semibold mt-0.5">MM200 {pct(row.extMa200)}</div>
                <div className="text-muted2 mono">20j {pct(row.ret20j)}</div>
              </div>
            </div>
          )}

          {bars && bars.length > 0 ? (
            <TechnicalChart data={bars} markers={markers ?? []} />
          ) : (
            <div className="card p-4 text-xs text-muted">
              Aucune série OHLCV disponible localement pour {symbol}.
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}
