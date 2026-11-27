"use client";
import {
  Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

const TT_STYLE = {
  background: "var(--surface)",
  border: "1px solid var(--border2)",
  borderRadius: 10,
  fontSize: 12,
  color: "var(--fg)",
};
const TT_LABEL = { color: "var(--muted)", fontWeight: 600 };
const TT_ITEM = { color: "var(--fg)" };
const HOVER = { fill: "color-mix(in srgb, var(--fg) 7%, transparent)" };
const PALETTE = ["var(--accent)", "#a855f7", "#22c55e", "#f59e0b", "#ec4899", "#3b82f6", "#14b8a6"];

export function VolEtVarChart({ rm, g }: { rm: any; g: any }) {
  const vols = [
    { name: "Annuelle", val: Number(((rm.vol_annualisee ?? 0) * 100).toFixed(1)), fill: "var(--accent)" },
    { name: "EWMA", val: Number(((rm.vol_ewma ?? 0) * 100).toFixed(1)), fill: "#f59e0b" },
    ...(g?.available ? [{ name: "GARCH", val: Number(((g.forecast_vol ?? 0) * 100).toFixed(1)), fill: "#f43f5e" }] : []),
  ];
  const vars = (rm.var_horizons ?? []).map((h: any) => ({
    name: `${h.days}j`,
    val: Number(((h.var_95 ?? 0) * 100).toFixed(2)),
  }));
  const vr = rm.vol_regime;
  const pctPos = Math.max(0, Math.min(100, (vr?.percentile ?? 0) * 100));
  const stateCol = vr?.state === "stress" ? "#f43f5e" : vr?.state === "calme" ? "#22c55e" : "#f59e0b";

  return (
    <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <div className="card p-4">
        <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
          Volatilité (%) — Annuelle · EWMA · GARCH
        </div>
        <div style={{ width: "100%", height: 170 }}>
          <ResponsiveContainer>
            <BarChart data={vols} margin={{ top: 6, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="name" tick={{ fontSize: 11, fill: "var(--muted)" }} />
              <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} />
              <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any) => [`${v} %`, "Volatilité"]} />
              <Bar dataKey="val" radius={[6, 6, 0, 0]}>
                {vols.map((e, i) => <Cell key={i} fill={e.fill} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="card p-4">
        <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
          VaR 95 % multi-horizon (Bâle 10j)
        </div>
        <div style={{ width: "100%", height: 170 }}>
          <ResponsiveContainer>
            <BarChart data={vars} margin={{ top: 6, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="name" tick={{ fontSize: 11, fill: "var(--muted)" }} />
              <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} />
              <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any) => [`−${v} %`, "VaR 95 %"]} />
              <Bar dataKey="val" fill="#f43f5e" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {vr?.available && (
        <div className="card p-4 flex flex-col justify-between">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold uppercase tracking-wide text-muted">Régime de volatilité</span>
            <span className="text-[11px] mono px-2 py-0.5 rounded-full font-semibold"
              style={{ background: `color-mix(in srgb, ${stateCol} 18%, transparent)`, color: stateCol }}>
              {String(vr.state).toUpperCase()}
            </span>
          </div>
          <div className="my-3">
            <div className="flex justify-between text-xs mono mb-1.5">
              <span className="text-muted">Vol réalisée <b>{(vr.current_vol * 100).toFixed(1)} %</b></span>
              <span style={{ color: stateCol }}>Percentile <b>{pctPos.toFixed(1)} %</b></span>
            </div>
            <div className="relative h-3 rounded-full overflow-hidden"
              style={{ background: "linear-gradient(90deg, #22c55e 0%, #f59e0b 50%, #f43f5e 100%)" }}>
              <div className="absolute top-0 bottom-0 w-1 bg-white shadow" style={{ left: `calc(${pctPos}% - 2px)` }} />
            </div>
            <div className="flex justify-between text-[10px] mono text-muted2 mt-1">
              <span>Calme &lt; {(vr.thresholds?.["calme<"] * 100).toFixed(1)}%</span>
              <span>Stress &gt; {(vr.thresholds?.["stress>"] * 100).toFixed(1)}%</span>
            </div>
          </div>
          <p className="text-[11px] text-muted2">
            Diagnostic uniquement (le bot pilote son exposition via <code>DD-target</code> + <code>regime_mult</code>).
          </p>
        </div>
      )}
    </section>
  );
}

export function StressTestsChart({ stress }: { stress: any }) {
  if (!stress?.scenarios?.length) return null;
  const rows = stress.scenarios.map((s: any) => ({
    name: String(s.name).replace(/\s*\(.*?\)/g, "").slice(0, 22),
    full: s.name,
    val: Number(((s.pnl_pct ?? 0) * 100).toFixed(1)),
  }));
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between flex-wrap gap-2 mb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Stress-tests macro (Impact P&L %)</h2>
        {stress.hedge && (
          <span className="text-[11px] mono text-muted">
            Pire : <b style={{ color: "#f43f5e" }}>{(stress.hedge.worst_pnl_pct * 100).toFixed(1)}%</b>
            {stress.hedge.needed && <> · Hedge indiciel ≈ <b>{(stress.hedge.hedge_pct * 100).toFixed(1)}%</b></>}
          </span>
        )}
      </div>
      <div style={{ width: "100%", height: 220 }}>
        <ResponsiveContainer>
          <BarChart data={rows} layout="vertical" margin={{ top: 4, right: 18, left: 10, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
            <XAxis type="number" tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} />
            <YAxis type="category" dataKey="name" tick={{ fontSize: 11, fill: "var(--muted)" }} width={120} />
            <ReferenceLine x={0} stroke="var(--border2)" />
            <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
              formatter={(v: any, _n: any, p: any) => [`${v > 0 ? "+" : ""}${v} %`, p?.payload?.full]} />
            <Bar dataKey="val" radius={[4, 4, 4, 4]}>
              {rows.map((r: any, i: number) => <Cell key={i} fill={r.val >= 0 ? "#22c55e" : "#f43f5e"} />)}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function BudgetRisqueChart({ rb }: { rb: any }) {
  if (!rb?.symbols?.length) return null;
  const rows = rb.symbols.map((s: string, i: number) => ({
    name: s,
    val: Number(((rb.contrib_pct[i] ?? 0) * 100).toFixed(1)),
  })).sort((a: any, b: any) => b.val - a.val);
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between flex-wrap gap-2 mb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">Budget de risque (contribution vol)</h2>
        <span className="text-[11px] mono text-muted">
          Vol <b>{((rb.portfolio_vol ?? 0) * 100).toFixed(1)}%</b> · diversif <b>×{rb.diversification_ratio}</b>
        </span>
      </div>
      <div className="flex flex-col sm:flex-row items-center gap-4">
        <div style={{ width: 165, height: 165 }} className="shrink-0">
          <ResponsiveContainer>
            <PieChart>
              <Pie data={rows} dataKey="val" nameKey="name" innerRadius={46} outerRadius={72} paddingAngle={2} strokeWidth={0}>
                {rows.map((_: any, i: number) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
              </Pie>
              <Tooltip contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any, n: any) => [`${v} % du risque`, n]} />
            </PieChart>
          </ResponsiveContainer>
        </div>
        <div className="flex-1 w-full space-y-2">
          {rows.slice(0, 7).map((r: any, i: number) => (
            <div key={r.name} className="space-y-0.5 text-xs">
              <div className="flex justify-between mono">
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} />
                  {r.name}
                </span>
                <b>{r.val} %</b>
              </div>
              <div className="h-1.5 rounded-full overflow-hidden" style={{ background: "var(--surface3)" }}>
                <div className="h-full rounded-full gauge-fill"
                  style={{ width: `${Math.min(100, r.val)}%`, background: PALETTE[i % PALETTE.length] }} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function AllocationOptimaleChart({ opt }: { opt: any }) {
  if (!opt?.symbols?.length) return null;
  const rows = opt.symbols.map((s: string, i: number) => ({
    symbol: s,
    Actuelle: Number(((opt.current?.[i] ?? 0) * 100).toFixed(1)),
    HRP: Number(((opt.hrp?.[i] ?? 0) * 100).toFixed(1)),
    "Min-Var": Number(((opt.min_variance?.[i] ?? 0) * 100).toFixed(1)),
    "Risk-Parity": Number(((opt.risk_parity?.[i] ?? 0) * 100).toFixed(1)),
  }));
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between flex-wrap gap-2 mb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">
          Allocation comparée (%) — Actuelle · HRP · Min-Var · Risk-Parity
        </h2>
        <div className="flex gap-3 text-[11px] text-muted">
          <span><span className="inline-block w-2 h-2 rounded-full mr-1" style={{ background: "var(--accent)" }} />Actuelle</span>
          <span><span className="inline-block w-2 h-2 rounded-full mr-1" style={{ background: "#3b82f6" }} />HRP</span>
          <span><span className="inline-block w-2 h-2 rounded-full mr-1" style={{ background: "#22c55e" }} />Min-Var</span>
          <span><span className="inline-block w-2 h-2 rounded-full mr-1" style={{ background: "#a855f7" }} />Risk-Parity</span>
        </div>
      </div>
      <div style={{ width: "100%", height: 240 }}>
        <ResponsiveContainer>
          <BarChart data={rows} margin={{ top: 6, right: 8, left: -12, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
            <XAxis dataKey="symbol" tick={{ fontSize: 11, fill: "var(--muted)" }} />
            <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} />
            <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
              formatter={(v: any, n: any) => [`${v} %`, n]} />
            <Bar dataKey="Actuelle" fill="var(--accent)" radius={[4, 4, 0, 0]} />
            <Bar dataKey="HRP" fill="#3b82f6" radius={[4, 4, 0, 0]} />
            <Bar dataKey="Min-Var" fill="#22c55e" radius={[4, 4, 0, 0]} />
            <Bar dataKey="Risk-Parity" fill="#a855f7" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
