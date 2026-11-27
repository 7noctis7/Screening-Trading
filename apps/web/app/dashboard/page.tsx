"use client";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  useDashboard,
  usePositions,
  useScreener,
  useSentiment,
} from "@/lib/api";
import { BandeauKillSwitch } from "@/components/BandeauKillSwitch";
import { CockpitExecution } from "@/components/CockpitExecution";
import { DiagnosticSatellite } from "@/components/DiagnosticSatellite";
import { VisualisationsPortefeuille } from "@/components/VisualisationsPortefeuille";
import { MetricCard } from "@/components/MetricCard";
import { PerformancePanel } from "@/components/PerformancePanel";
import { EquityChart } from "@/components/EquityChart";
import { PositionsAlertsTable } from "@/components/PositionsAlertsTable";
import { RegimeBanner } from "@/components/RegimeBanner";
import { VixPlaybook } from "@/components/VixPlaybook";
import { SentimentBanner } from "@/components/SentimentBanner";
import CompositionModeleVsReel from "@/components/CompositionModeleVsReel";
import EcartReplication from "@/components/EcartReplication";
import { DateArrete } from "@/components/DateArrete";
import { QueryError } from "@/components/QueryError";
import { PageSkeleton } from "@/components/ui";
import { couleurLigne } from "@/lib/couleurs";
import { rebase } from "@/lib/metrics";

const pct = (x?: number | null) => (x == null ? "—" : `${(x * 100).toFixed(1)}%`);
const PERIODS: [string, number][] = [["1A", 1], ["3A", 3], ["5A", 5], ["Tout", 0]];

type Tab = "perf" | "ecarts" | "marche";
const TABS: [Tab, string][] = [
  ["perf", "Performance & Allocation"],
  ["ecarts", "Portefeuille & Écarts"],
  ["marche", "Marché & Signaux"],
];

export default function Dashboard() {
  const { data: d, isError, error, refetch } = useDashboard();
  const { data: pos } = usePositions();
  const { data: s } = useScreener();
  const { data: sent } = useSentiment();
  const [years, setYears] = useState(0);
  const [tab, setTab] = useState<Tab>("perf");

  useEffect(() => {
    document.documentElement.classList.add("plain");
    return () => document.documentElement.classList.remove("plain");
  }, []);

  const eqFull: { t: string; v: number }[] = d?.equity ?? [];
  const sliced = useMemo(() => {
    if (!years || !eqFull.length) return eqFull;
    const last = new Date(eqFull[eqFull.length - 1].t);
    const cut = new Date(last);
    cut.setFullYear(cut.getFullYear() - years);
    return eqFull.filter((p) => new Date(p.t) >= cut);
  }, [eqFull, years]);

  const chartEquity = useMemo(() => rebase(sliced), [sliced]);
  const chartBench = useMemo(() => {
    const src = d?.benchmarks as Record<string, any[]> | undefined;
    if (!src) return src;
    const cutT = sliced[0]?.t ?? "";
    const out: Record<string, any[]> = {};
    for (const [k, arr] of Object.entries(src)) {
      out[k] = rebase(years ? arr.filter((p) => p.t >= cutT) : arr);
    }
    return out;
  }, [d?.benchmarks, sliced, years]);

  if (isError && !d) return <QueryError error={error} onRetry={() => refetch()} quoi="le tableau de bord" />;
  if (!d) return <PageSkeleton />;

  const m = d.metrics ?? {};
  const ac = d.account_compare;
  const estXiii = (n: string) => /xiii/i.test(n);
  const acNames = Object.keys(ac?.series ?? {}).filter((n) => !estXiii(n));
  const acMain = acNames[0];
  const acBench = Object.fromEntries(acNames.slice(1).map((n) => [n, ac.series[n]]));
  const acKpis = (ac?.kpis ?? []).filter((k: any) => !estXiii(String(k?.name ?? "")));

  return (
    <main className="max-w-6xl mx-auto p-5 sm:p-6 space-y-4 animate-fade-up">
      {/* En-tête minimaliste */}
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 flex-wrap">
          <h1 className="text-xl font-semibold tracking-tight">Dashboard</h1>
          {d.strategy_label && (
            <span className="text-xs px-2.5 py-0.5 rounded-full border border-border text-muted">
              {d.strategy_label}
            </span>
          )}
          <DateArrete date={d.as_of} quoi="Snapshot" />
        </div>
        <div className="flex items-center gap-1.5">
          {PERIODS.map(([lab, y]) => (
            <button key={lab} type="button" onClick={() => setYears(y)}
              className="px-2.5 py-1 text-xs rounded-full border transition-colors"
              style={{
                borderColor: years === y ? "var(--accent)" : "var(--border)",
                color: years === y ? "var(--fg)" : "var(--muted)",
                background: years === y ? "color-mix(in srgb, var(--accent) 14%, transparent)" : "transparent",
              }}>
              {lab}
            </button>
          ))}
        </div>
      </header>

      {/* Statut marché/cadence + alertes conditionnelles uniquement */}
      <CockpitExecution compact />
      <BandeauKillSwitch etat={pos?.kill_switch} />
      <DiagnosticSatellite diag={d.preset_diagnostic} compact />

      {/* 5 KPIs héros épurés */}
      <section className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <MetricCard hero label="Gain total" value={pct(m.total_return)} tone={(m.total_return ?? 0) >= 0 ? "pos" : "neg"} />
        <MetricCard hero label="CAGR" value={pct(m.cagr)} tone={(m.cagr ?? 0) >= 0 ? "pos" : "neg"} />
        <MetricCard hero label="Sharpe" value={m.sharpe != null ? m.sharpe.toFixed(2) : "—"} />
        <MetricCard hero label="Sortino" value={m.sortino != null ? m.sortino.toFixed(2) : "—"} />
        <MetricCard hero label="Max DD" value={pct(m.max_drawdown)} tone="neg" />
      </section>

      {/* Navigation par onglets (évite la surcharge verticale) */}
      <div className="flex items-center justify-between flex-wrap gap-2 border-b border-border pb-2" role="tablist">
        <div className="flex items-center gap-1.5 flex-wrap">
          {TABS.map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id}
              onClick={() => setTab(id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-colors border ${
                tab === id
                  ? "bg-surfaceAlt text-fg border-border2"
                  : "text-muted hover:text-fg border-transparent"
              }`}>
              {label}
            </button>
          ))}
        </div>
        <Link href="/positions" className="text-xs text-accent hover:underline">
          Voir le compte réel →
        </Link>
      </div>

      {/* Onglet 1 : Performance & Allocation */}
      {tab === "perf" && (
        <div className="space-y-4">
          <PerformancePanel equity={chartEquity} benchmarks={chartBench} />
          <VisualisationsPortefeuille />
          {ac?.available && acMain && (
            <section className="card p-4 space-y-3 overflow-x-auto">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">
                  Compte réel vs indices (base 100)
                </h2>
                <span className="text-[11px] mono text-muted2">{ac.window?.[0]} → {ac.window?.[1]}</span>
              </div>
              <EquityChart series={ac.series[acMain]} benchmarks={acBench} height={240} title="Compte réel vs indices — base 100" />
              <table className="w-full text-xs">
                <thead className="text-muted">
                  <tr>
                    <th className="text-left font-normal pb-1.5">Ligne</th>
                    <th className="text-right font-normal pb-1.5">Gain</th>
                    <th className="text-right font-normal pb-1.5">CAGR</th>
                    <th className="text-right font-normal pb-1.5">Sharpe</th>
                    <th className="text-right font-normal pb-1.5">Max DD</th>
                  </tr>
                </thead>
                <tbody className="mono">
                  {acKpis.map((k: any) => (
                    <tr key={k.name} className="border-t border-border">
                      <td className="py-1.5 font-sans" style={{ color: couleurLigne(k.name) }}>{k.name}</td>
                      <td className="text-right">{(k.return * 100).toFixed(1)}%</td>
                      <td className="text-right">{(k.cagr * 100).toFixed(1)}%</td>
                      <td className="text-right">{k.sharpe?.toFixed(2)}</td>
                      <td className="text-right" style={{ color: "var(--neg)" }}>{(k.maxdd * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </div>
      )}

      {/* Onglet 2 : Portefeuille & Écarts */}
      {tab === "ecarts" && (
        <div className="space-y-4">
          <section className="card p-4">
            <CompositionModeleVsReel
              modele={(d.preset_allocation ?? []).map((a: any) => ({ symbol: a.symbol, value: a.notional }))}
              reel={pos?.real_positions ?? d.real_positions ?? []}
            />
            <EcartReplication r={d.replication} />
          </section>
          <PositionsAlertsTable positions={d.real_positions} alerts={d.earnings_risk} />
        </div>
      )}

      {/* Onglet 3 : Marché & Signaux */}
      {tab === "marche" && (
        <div className="space-y-4">
          <RegimeBanner regime={d.regime} />
          <VixPlaybook vix={d.vix} playbook={d.vix_playbook} series={d.vix_series} />
          <SentimentBanner sentiment={sent} />
          <section className="card p-4 overflow-x-auto">
            <h2 className="text-xs font-semibold uppercase tracking-wide text-muted mb-3">
              Top 10 Screener
            </h2>
            <table className="w-full text-xs">
              <thead className="text-muted">
                <tr>
                  <th className="text-left font-normal pb-1.5">#</th>
                  <th className="text-left font-normal pb-1.5">Actif</th>
                  <th className="text-left font-normal pb-1.5">Secteur</th>
                  <th className="text-right font-normal pb-1.5">Score</th>
                  <th className="text-left font-normal pb-1.5 pl-4">Signal</th>
                </tr>
              </thead>
              <tbody className="mono">
                {(s?.rows ?? []).slice(0, 10).map((r: any) => (
                  <tr key={r.symbol} className="border-t border-border">
                    <td className="py-1.5 text-muted">{r.rank}</td>
                    <td className="font-semibold">
                      <Link href={`/fiche?sym=${encodeURIComponent(r.symbol)}`} className="text-accent hover:underline">
                        {r.symbol}
                      </Link>
                    </td>
                    <td className="text-muted font-sans">{r.sector}</td>
                    <td className="text-right">{r.score?.toFixed(3)}</td>
                    <td className="pl-4 text-muted font-sans">{r.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </main>
  );
}
