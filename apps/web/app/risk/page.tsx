"use client";
import { useEffect, useState } from "react";
import { usePortfolio, usePositions } from "@/lib/api";
import { PageSkeleton } from "@/components/ui";
import { QueryError } from "@/components/QueryError";
import { BandeauKillSwitch } from "@/components/BandeauKillSwitch";
import { CockpitExecution } from "@/components/CockpitExecution";
import { MetricCard } from "@/components/MetricCard";
import { Simulator } from "@/components/Simulator";
import {
  AllocationOptimaleChart,
  BudgetRisqueChart,
  StressTestsChart,
  VolEtVarChart,
} from "@/components/RiskCharts";

const pct = (x?: number | null) => (x == null || !Number.isFinite(x) ? "—" : `${(x * 100).toFixed(1)}%`);

type Tab = "risque" | "alloc" | "mc";
const TABS: [Tab, string][] = [
  ["risque", "Risque & Stress"],
  ["alloc", "Allocation & Modèles"],
  ["mc", "Simulateur Monte Carlo"],
];

export default function Risk() {
  const { data, isError, error, refetch } = usePortfolio();
  const { data: pos } = usePositions();
  const [tab, setTab] = useState<Tab>("risque");

  useEffect(() => {
    document.documentElement.classList.add("plain");
    return () => document.documentElement.classList.remove("plain");
  }, []);

  if (isError && !data) return <QueryError error={error} onRetry={() => refetch()} quoi="l'analyse de risque" />;
  if (!data) return <PageSkeleton />;

  const a = data.analysis ?? {};
  const rm = a.risk ?? {};
  const rb = a.risk_budget;
  const lim = a.limits;
  const stress = a.stress;
  const opt = a.optimal_allocation;
  const ms = a.multi_strategy;
  const g = rm.garch;
  const vb = rm.var_backtest;
  const fr = rm.factor_risk;
  const reco = a.recommended_allocation;

  return (
    <main className="max-w-6xl mx-auto p-5 sm:p-6 space-y-4 animate-fade-up">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 flex-wrap">
          <h1 className="text-xl font-semibold tracking-tight">Risque</h1>
          {data.strategy_label && (
            <span className="text-xs px-2.5 py-0.5 rounded-full border border-border text-muted">
              {data.strategy_label}
            </span>
          )}
        </div>
        <span className="text-[11px] text-muted">
          Actif sur le bot : <b>ERC · DD-target · Portail · Kill-switch</b> · Autres blocs : diagnostic
        </span>
      </header>

      <CockpitExecution />
      <BandeauKillSwitch etat={pos?.kill_switch} />

      {/* 4 KPIs héros */}
      <section className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <MetricCard hero label="VaR 95 % (1j)" value={pct(rm.var_95)} tone="neg" />
        <MetricCard hero label="CVaR 95 %" value={pct(rm.cvar_95)} tone="neg" />
        <MetricCard hero label="Vol prévue (GARCH)" value={pct(g?.available ? g.forecast_vol : rm.vol_annualisee)} />
        <MetricCard hero label="PSR / DSR" value={`${pct(rm.psr)} / ${pct(rm.dsr)}`} />
      </section>

      {/* Onglets */}
      <div className="flex items-center gap-1.5 flex-wrap border-b border-border pb-2" role="tablist">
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

      {/* Onglet 1 : Risque & Stress */}
      {tab === "risque" && (
        <div className="space-y-4">
          <VolEtVarChart rm={rm} g={g} />
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <StressTestsChart stress={stress} />
            <BudgetRisqueChart rb={rb} />
          </div>

          <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {lim && (
              <div className="card p-4 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Concentration & limites</h2>
                  <span className="text-xs mono">
                    HHI <b>{lim.hhi}</b> · N eff. <b>{lim.effective_n}</b> ·{" "}
                    <b style={{ color: lim.ok ? "#22c55e" : "#f59e0b" }}>
                      {lim.ok ? "conforme" : `${lim.breaches.length} alerte(s)`}
                    </b>
                  </span>
                </div>
                {lim.breaches?.length > 0 && (
                  <div className="space-y-1 text-xs pt-1 border-t border-border">
                    {lim.breaches.map((b: any, i: number) => (
                      <div key={i} className="flex justify-between" style={{ color: "#f59e0b" }}>
                        <span>⚠️ {b.type} — {b.label}</span>
                        <span className="mono">{(b.weight * 100).toFixed(1)}% &gt; {(b.limit * 100).toFixed(0)}%</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {(vb || fr?.available || g?.available) && (
              <div className="card p-4">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
                  Validation statistique & structure
                </h2>
                <div className="grid grid-cols-3 gap-3 text-xs">
                  {vb && (
                    <div>
                      <div className="text-muted">Kupiec VaR</div>
                      <div className="mono font-semibold mt-0.5" style={{ color: vb.pass ? "#22c55e" : "#f59e0b" }}>
                        {vb.pass ? "OK" : "KO"} · p={vb.p_value}
                      </div>
                      <div className="text-muted2 mono">{vb.breaches}/{vb.n}</div>
                    </div>
                  )}
                  {fr?.available && (
                    <div>
                      <div className="text-muted">Systématique (ACP)</div>
                      <div className="mono font-semibold mt-0.5">{pct(fr.systematic_pct)}</div>
                      <div className="text-muted2 mono">{fr.effective_factors} facteurs</div>
                    </div>
                  )}
                  {g?.available && (
                    <div>
                      <div className="text-muted">GARCH α+β</div>
                      <div className="mono font-semibold mt-0.5">{g.persistence}</div>
                      <div className="text-muted2 mono">α={g.alpha} · β={g.beta}</div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      {/* Onglet 2 : Allocation & Modèles */}
      {tab === "alloc" && (
        <div className="space-y-4">
          <AllocationOptimaleChart opt={opt} />
          {reco?.available && (
            <section className="card p-4 overflow-x-auto">
              <div className="flex items-center justify-between flex-wrap gap-2 mb-2">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">
                  Risk-Parity · DD-cible {(reco.dd_target * 100).toFixed(0)}%
                </h2>
                <span className="text-xs mono text-muted">
                  Exposition <b>{pct(reco.gross_exposure)}</b> · Cash <b>{pct(reco.cash_pct)}</b>
                </span>
              </div>
              <table className="w-full text-xs mono">
                <thead className="text-muted">
                  <tr>
                    <th className="text-left font-normal pb-1.5">Actif</th>
                    <th className="text-right font-normal pb-1.5">Actuelle</th>
                    <th className="text-right font-normal pb-1.5">Risk-Parity</th>
                    <th className="text-right font-normal pb-1.5">Cible DD</th>
                  </tr>
                </thead>
                <tbody>
                  {reco.rows.map((r: any) => (
                    <tr key={r.symbol} className="border-t border-border">
                      <td className="py-1.5 font-sans font-medium">{r.symbol}</td>
                      <td className="text-right text-muted">{(r.current * 100).toFixed(1)}%</td>
                      <td className="text-right">{(r.risk_parity * 100).toFixed(1)}%</td>
                      <td className="text-right" style={{ color: "var(--accent2)" }}>{(r.target * 100).toFixed(1)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          {ms?.available && (
            <section className="card p-4 overflow-x-auto">
              <div className="flex items-center justify-between mb-2">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Comparateur multi-stratégie</h2>
                <span className="text-xs text-muted">Meilleure : <b className="text-fg">{ms.best}</b></span>
              </div>
              <table className="w-full text-xs mono">
                <thead className="text-muted">
                  <tr>
                    <th className="text-left font-normal pb-1.5">Stratégie</th>
                    <th className="text-right font-normal pb-1.5">Rendement</th>
                    <th className="text-right font-normal pb-1.5">Sharpe</th>
                    <th className="text-right font-normal pb-1.5">Max DD</th>
                    <th className="text-right font-normal pb-1.5">Exposition</th>
                  </tr>
                </thead>
                <tbody>
                  {[...ms.strategies, ms.combined].map((s: any) => (
                    <tr key={s.name} className="border-t border-border">
                      <td className="py-1.5 font-sans">{s.name}</td>
                      <td className="text-right" style={{ color: s.total_return >= 0 ? "#22c55e" : "#f43f5e" }}>{pct(s.total_return)}</td>
                      <td className="text-right">{s.sharpe}</td>
                      <td className="text-right" style={{ color: "#f43f5e" }}>{pct(s.max_drawdown)}</td>
                      <td className="text-right text-muted">{pct(s.exposure)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </div>
      )}

      {/* Onglet 3 : Simulateur Monte Carlo */}
      {tab === "mc" && <Simulator />}
    </main>
  );
}
