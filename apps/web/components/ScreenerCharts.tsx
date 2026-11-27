"use client";
import { useMemo } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, Scatter, ScatterChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis, ZAxis,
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
const PALETTE = ["var(--accent)", "#a855f7", "#22c55e", "#f59e0b", "#ec4899", "#3b82f6", "#14b8a6", "#94a3b8"];
const VERDICT_COL: Record<string, string> = {
  bon: "#22c55e",
  moyen: "#f59e0b",
  prudence: "#f43f5e",
  inconnu: "var(--accent)",
};

export function ScreenerCharts({
  rows,
  onSelect,
}: {
  rows: any[];
  onSelect?: (row: any) => void;
}) {
  const { scatter, topScores, secteurs } = useMemo(() => {
    const sc = rows
      .filter((r) => r.ret_12m != null && r.drawdown != null)
      .slice(0, 60)
      .map((r) => ({
        symbol: r.symbol,
        dd: Number(((r.drawdown ?? 0) * 100).toFixed(1)),
        ret: Number(((r.ret_12m ?? 0) * 100).toFixed(1)),
        score: Number((r.score ?? 0).toFixed(2)),
        col: VERDICT_COL[r._v?.verdict ?? "inconnu"] ?? "var(--accent)",
        raw: r,
      }));

    const top = rows
      .slice(0, 10)
      .map((r) => ({
        symbol: r.symbol,
        score: Number((r.score ?? 0).toFixed(2)),
        col: VERDICT_COL[r._v?.verdict ?? "inconnu"] ?? "var(--accent)",
        raw: r,
      }));

    const map = new Map<string, number>();
    for (const r of rows) {
      const sec = String(r.sector || r.asset_class || "Autre");
      map.set(sec, (map.get(sec) ?? 0) + 1);
    }
    const secs = [...map.entries()]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 7)
      .map(([name, value]) => ({ name, value }));

    return { scatter: sc, topScores: top, secteurs: secs };
  }, [rows]);

  if (!rows.length) return null;

  return (
    <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 animate-fade-up">
      {/* 1. Nuage de points Risque (Drawdown) vs Rendement 12M */}
      <div className="card p-4">
        <div className="flex items-center justify-between text-xs mb-2">
          <span className="font-semibold uppercase tracking-wide text-muted">Momentum 12M vs Drawdown</span>
          <span className="text-[10px] text-muted2">Haut-droit = optimal</span>
        </div>
        <div style={{ width: "100%", height: 200 }}>
          <ResponsiveContainer>
            <ScatterChart margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis type="number" dataKey="dd" name="Drawdown" unit="%" tick={{ fontSize: 10, fill: "var(--muted2)" }} />
              <YAxis type="number" dataKey="ret" name="12M" unit="%" tick={{ fontSize: 10, fill: "var(--muted2)" }} />
              <ZAxis type="number" dataKey="score" range={[36, 120]} />
              <Tooltip
                cursor={{ strokeDasharray: "3 3", stroke: "var(--border2)" }}
                contentStyle={TT_STYLE}
                labelStyle={TT_LABEL}
                itemStyle={TT_ITEM}
                formatter={(v: any, name: any) => [`${v}%`, name]}
                labelFormatter={(_l, payload: any) => payload?.[0]?.payload?.symbol ?? ""}
              />
              <Scatter
                data={scatter}
                onClick={(pt: any) => pt?.raw && onSelect?.(pt.raw)}
                style={{ cursor: onSelect ? "pointer" : "default" }}
              >
                {scatter.map((p, i) => <Cell key={i} fill={p.col} fillOpacity={0.85} />)}
              </Scatter>
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 2. Top 10 Scores */}
      <div className="card p-4">
        <div className="flex items-center justify-between text-xs mb-2">
          <span className="font-semibold uppercase tracking-wide text-muted">Top 10 Notes du classement</span>
          <span className="text-[10px] text-muted2">Cliquer pour détailler</span>
        </div>
        <div style={{ width: "100%", height: 200 }}>
          <ResponsiveContainer>
            <BarChart data={topScores} layout="vertical" margin={{ top: 4, right: 14, left: 0, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
              <XAxis type="number" tick={{ fontSize: 10, fill: "var(--muted2)" }} />
              <YAxis type="category" dataKey="symbol" tick={{ fontSize: 10, fill: "var(--muted)" }} width={52} />
              <Tooltip cursor={HOVER} contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                formatter={(v: any) => [String(v), "Score"]} />
              <Bar
                dataKey="score"
                radius={[0, 4, 4, 0]}
                onClick={(d: any) => d?.raw && onSelect?.(d.raw)}
                style={{ cursor: onSelect ? "pointer" : "default" }}
              >
                {topScores.map((r, i) => <Cell key={i} fill={r.col} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* 3. Donut Répartition sectorielle */}
      <div className="card p-4 flex flex-col justify-between">
        <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
          Secteurs des candidats ({rows.length})
        </div>
        <div className="flex items-center gap-3">
          <div style={{ width: 140, height: 140 }} className="shrink-0">
            <ResponsiveContainer>
              <PieChart>
                <Pie data={secteurs} dataKey="value" nameKey="name" innerRadius={38} outerRadius={62} paddingAngle={2} strokeWidth={0}>
                  {secteurs.map((_, i) => <Cell key={i} fill={PALETTE[i % PALETTE.length]} />)}
                </Pie>
                <Tooltip contentStyle={TT_STYLE} labelStyle={TT_LABEL} itemStyle={TT_ITEM}
                  formatter={(v: any, n: any) => [`${v} titre(s)`, n]} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="flex-1 min-w-0 space-y-1.5 text-xs">
            {secteurs.map((s, i) => (
              <div key={s.name} className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 truncate">
                  <span className="w-2 h-2 rounded-full shrink-0" style={{ background: PALETTE[i % PALETTE.length] }} />
                  <span className="truncate text-muted">{s.name}</span>
                </span>
                <b className="mono shrink-0">{s.value}</b>
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
