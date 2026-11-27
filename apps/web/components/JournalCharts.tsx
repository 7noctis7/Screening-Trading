"use client";
import { useMemo } from "react";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ReferenceLine,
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
const usd = (x: number) => `${Math.round(x).toLocaleString("fr-FR")} $`;

export function JournalCharts({ rows }: { rows: any[] }) {
  const { cumul, dist, parSym } = useMemo(() => {
    const clos = rows
      .filter((r) => r.pnl_net != null && (r.exit_ts || r.entry_ts))
      .sort((a, b) => String(a.exit_ts || a.entry_ts).localeCompare(String(b.exit_ts || b.entry_ts)));

    // 1. P&L cumulé chronologique
    let acc = 0;
    const cum: { d: string; pnl: number }[] = [];
    for (const r of clos) {
      acc += Number(r.pnl_net) || 0;
      const d = String(r.exit_ts || r.entry_ts).slice(0, 10);
      if (cum.length && cum[cum.length - 1].d === d) cum[cum.length - 1].pnl = Math.round(acc * 100) / 100;
      else cum.push({ d, pnl: Math.round(acc * 100) / 100 });
    }

    // 2. Distribution des rendements par trade (pnl_pct)
    const buckets: { label: string; min: number; max: number; n: number; pos: boolean }[] = [
      { label: "< -5%", min: -Infinity, max: -0.05, n: 0, pos: false },
      { label: "-5/-2%", min: -0.05, max: -0.02, n: 0, pos: false },
      { label: "-2/0%", min: -0.02, max: 0, n: 0, pos: false },
      { label: "0/+2%", min: 0, max: 0.02, n: 0, pos: true },
      { label: "+2/+5%", min: 0.02, max: 0.05, n: 0, pos: true },
      { label: "> +5%", min: 0.05, max: Infinity, n: 0, pos: true },
    ];
    for (const r of clos) {
      if (r.pnl_pct == null) continue;
      const v = Number(r.pnl_pct);
      const b = buckets.find((x) => v >= x.min && v < x.max) ?? buckets[buckets.length - 1];
      b.n += 1;
    }

    // 3. Top gagnants & perdants cumulés par symbole
    const map = new Map<string, number>();
    for (const r of clos) {
      const sym = String(r.symbol || "?");
      map.set(sym, (map.get(sym) ?? 0) + (Number(r.pnl_net) || 0));
    }
    const allSyms = [...map.entries()].map(([symbol, pnl]) => ({ symbol, pnl: Math.round(pnl) }));
    allSyms.sort((a, b) => b.pnl - a.pnl);
    const topPos = allSyms.filter((x) => x.pnl > 0).slice(0, 4);
    const topNeg = allSyms.filter((x) => x.pnl < 0).slice(-4);
    const combined = [...topPos, ...topNeg].sort((a, b) => b.pnl - a.pnl);

    return { cumul: cum, dist: buckets, parSym: combined };
  }, [rows]);

  if (!cumul.length) return null;
  const lastPnl = cumul[cumul.length - 1]?.pnl ?? 0;
  const lineCol = lastPnl >= 0 ? "#22c55e" : "#f43f5e";

  return (
    <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 animate-fade-up">
      {/* 1. P&L cumulé */}
      <div className="card p-4">
        <div className="flex items-center justify-between text-xs mb-2">
          <span className="font-semibold uppercase tracking-wide text-muted">P&L réalisé cumulé ($)</span>
          <b className="mono" style={{ color: lineCol }}>{usd(lastPnl)}</b>
        </div>
        <div style={{ width: "100%", height: 185 }}>
          <ResponsiveContainer>
            <AreaChart data={cumul} margin={{ top: 6, right: 8, left: -12, bottom: 0 }}>
              <defs>
                <linearGradient id="jPnlGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={lineCol} stopOpacity={0.35} />
                  <stop offset="100%" stopColor={lineCol} stopOpacity={0.02} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="d" tick={{ fontSize: 10, fill: "var(--muted2)" }} minTickGap={35} />
              <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${Math.round(v)}$`} />
              <ReferenceLine y={0} stroke="var(--border2)" />
              <Tooltip contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any) => [usd(Number(v)), "Cumul réalisé"]} />
              <Area type="monotone" dataKey="pnl" stroke={lineCol} strokeWidth={1.8} fill="url(#jPnlGrad)" isAnimationActive={false} />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 2. Distribution des trades */}
      <div className="card p-4">
        <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
          Distribution des trades (%)
        </div>
        <div style={{ width: "100%", height: 185 }}>
          <ResponsiveContainer>
            <BarChart data={dist} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="label" tick={{ fontSize: 10, fill: "var(--muted)" }} />
              <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} allowDecimals={false} />
              <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any) => [`${v} trade(s)`, "Effectif"]} />
              <Bar dataKey="n" radius={[5, 5, 0, 0]}>
                {dist.map((b, i) => <Cell key={i} fill={b.pos ? "#22c55e" : "#f43f5e"} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 3. Top gagnants & perdants */}
      <div className="card p-4">
        <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
          Top contributeurs & détracteurs ($)
        </div>
        <div style={{ width: "100%", height: 185 }}>
          <ResponsiveContainer>
            <BarChart data={parSym} layout="vertical" margin={{ top: 4, right: 12, left: 4, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
              <XAxis type="number" tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}$`} />
              <YAxis type="category" dataKey="symbol" tick={{ fontSize: 10, fill: "var(--muted)" }} width={58} />
              <ReferenceLine x={0} stroke="var(--border2)" />
              <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any) => [usd(Number(v)), "P&L net"]} />
              <Bar dataKey="pnl" radius={[4, 4, 4, 4]}>
                {parSym.map((r, i) => <Cell key={i} fill={r.pnl >= 0 ? "#22c55e" : "#f43f5e"} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </section>
  );
}
