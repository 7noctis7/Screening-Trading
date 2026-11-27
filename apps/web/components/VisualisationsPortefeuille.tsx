"use client";
import { useMemo } from "react";
import {
  Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Pie, PieChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { useExecutionStatus } from "@/lib/api";

const usd = (x?: number | null) => `${Math.round(x ?? 0).toLocaleString("fr-FR")} $`;
const pct = (x?: number | null) => `${((x ?? 0) * 100).toFixed(1)} %`;

const POCHE_COLORS = ["var(--accent)", "#a855f7", "#64748b"];

type EquityPt = { t: string; v: number };

export function UnderwaterChart({
  equity,
  titre = "Drawdown sous l'eau (Underwater)",
}: {
  equity?: EquityPt[];
  titre?: string;
}) {
  const data = useMemo(() => {
    if (!equity || equity.length < 3) return [];
    let peak = equity[0].v || 1;
    const out: { t: string; dd: number }[] = [];
    const step = Math.max(1, Math.floor(equity.length / 260));
    for (let i = 0; i < equity.length; i += step) {
      const pt = equity[i];
      if (pt.v > peak) peak = pt.v;
      out.push({ t: String(pt.t).slice(0, 10), dd: Number((((pt.v / peak) - 1) * 100).toFixed(2)) });
    }
    const last = equity[equity.length - 1];
    if (last.v > peak) peak = last.v;
    const lastT = String(last.t).slice(0, 10);
    if (!out.length || out[out.length - 1].t !== lastT) {
      out.push({ t: lastT, dd: Number((((last.v / peak) - 1) * 100).toFixed(2)) });
    }
    return out;
  }, [equity]);

  if (data.length < 3) return null;
  const pire = Math.min(...data.map((d) => d.dd));
  const actuel = data[data.length - 1].dd;

  return (
    <section className="card p-4 animate-fade-up">
      <div className="flex items-center justify-between gap-2 flex-wrap mb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">{titre}</h2>
        <div className="text-xs mono flex gap-3">
          <span>Actuel : <b style={{ color: actuel < -5 ? "#f43f5e" : "var(--fg)" }}>{actuel.toFixed(1)} %</b></span>
          <span>Pire : <b style={{ color: "#f43f5e" }}>{pire.toFixed(1)} %</b></span>
        </div>
      </div>
      <div style={{ width: "100%", height: 180 }}>
        <ResponsiveContainer>
          <AreaChart data={data} margin={{ top: 4, right: 12, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="ddGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#f43f5e" stopOpacity={0.08} />
                <stop offset="100%" stopColor="#f43f5e" stopOpacity={0.42} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
            <XAxis dataKey="t" tick={{ fontSize: 10, fill: "var(--muted2)" }} minTickGap={40} />
            <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} domain={["auto", 0]} width={44} />
            <Tooltip
              contentStyle={{ background: "var(--surface)", border: "1px solid var(--border2)", borderRadius: 10, fontSize: 12, color: "var(--fg)" }}
              labelStyle={{ color: "var(--muted)", fontWeight: 600 }}
              itemStyle={{ color: "var(--fg)" }}
              formatter={(v: any) => [`${Number(v).toFixed(2)} %`, "Drawdown"]}
            />
            <Area type="monotone" dataKey="dd" stroke="#f43f5e" strokeWidth={1.6} fill="url(#ddGrad)" isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

export function VisualisationsPortefeuille({
  lignes,
}: {
  lignes?: { symbol: string; poidsReel: number; poidsCible: number }[];
}) {
  const { data } = useExecutionStatus();
  const poches = data?.poches;
  const secteurs = (data?.secteurs ?? []).slice(0, 8);

  const pieReel = useMemo(() => {
    if (!poches) return [];
    return [
      { name: "Cœur QQQ", value: Math.round((poches.coeur?.poids_reel ?? 0) * 1000) / 10, usd: poches.coeur?.valeur ?? 0, pnl: poches.coeur?.pnl ?? 0 },
      { name: "Satellite", value: Math.round((poches.satellite?.poids_reel ?? 0) * 1000) / 10, usd: poches.satellite?.valeur ?? 0, pnl: poches.satellite?.pnl ?? 0 },
      { name: "Espèces", value: Math.round((poches.cash?.poids_reel ?? 0) * 1000) / 10, usd: poches.cash?.valeur ?? 0, pnl: 0 },
    ].filter((d) => d.value > 0);
  }, [poches]);

  const barLignes = useMemo(() => {
    return (lignes ?? [])
      .map((r) => ({
        symbol: r.symbol,
        reel: Number(((r.poidsReel ?? 0) * 100).toFixed(2)),
        cible: Number(((r.poidsCible ?? 0) * 100).toFixed(2)),
      }))
      .sort((a, b) => Math.max(b.reel, b.cible) - Math.max(a.reel, a.cible))
      .slice(0, 12);
  }, [lignes]);

  const barSecteurs = useMemo(() => {
    return secteurs.map((s: any) => ({
      secteur: String(s.secteur).slice(0, 22),
      reel: Number(((s.poids_reel ?? 0) * 100).toFixed(1)),
      cible: Number(((s.poids_cible ?? 0) * 100).toFixed(1)),
    }));
  }, [secteurs]);

  if (!poches && !barLignes.length) return null;

  return (
    <section className="grid grid-cols-1 lg:grid-cols-3 gap-4 animate-fade-up">
      {/* 1. Donut Cœur QQQ / Satellite / Espèces */}
      {poches && (
        <div className="card p-4 flex flex-col justify-between">
          <div className="text-xs font-semibold uppercase tracking-wide text-muted mb-2">
            Allocation par poche (Réel vs Cible)
          </div>
          <div className="flex items-center gap-3">
            <div style={{ width: 130, height: 130 }} className="shrink-0">
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={pieReel} dataKey="value" nameKey="name" innerRadius={38} outerRadius={58} paddingAngle={2} strokeWidth={0}>
                    {pieReel.map((_, i) => <Cell key={i} fill={POCHE_COLORS[i % POCHE_COLORS.length]} />)}
                  </Pie>
                  <Tooltip
                    contentStyle={{ background: "var(--surface)", border: "1px solid var(--border2)", borderRadius: 10, fontSize: 12, color: "var(--fg)" }}
                    labelStyle={{ color: "var(--muted)", fontWeight: 600 }}
                    itemStyle={{ color: "var(--fg)" }}
                    formatter={(v: any, _n: any, p: any) => [`${v} % (${usd(p?.payload?.usd)})`, p?.payload?.name]}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
            <div className="space-y-2 text-xs flex-1 min-w-0">
              {[
                { p: poches.coeur, col: POCHE_COLORS[0] },
                { p: poches.satellite, col: POCHE_COLORS[1] },
                { p: poches.cash, col: POCHE_COLORS[2] },
              ].map(({ p, col }) => (
                <div key={p.label} className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 truncate">
                    <span className="w-2 h-2 rounded-full shrink-0" style={{ background: col }} />
                    <span className="truncate">{p.label}</span>
                  </span>
                  <span className="mono text-right shrink-0">
                    <b>{pct(p.poids_reel)}</b>
                    <span className="text-muted2"> / {pct(p.poids_cible)}</span>
                  </span>
                </div>
              ))}
              <div className="pt-1.5 border-t border-border text-[11px] text-muted flex justify-between">
                <span>P&L Cœur : <b style={{ color: (poches.coeur?.pnl ?? 0) >= 0 ? "var(--pos)" : "var(--neg)" }}>{usd(poches.coeur?.pnl)}</b></span>
                <span>Sat. : <b style={{ color: (poches.satellite?.pnl ?? 0) >= 0 ? "var(--pos)" : "var(--neg)" }}>{usd(poches.satellite?.pnl)}</b></span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 2. Barres Réel vs Cible par ligne */}
      {barLignes.length > 0 && (
        <div className="card p-4">
          <div className="flex items-center justify-between text-xs mb-2">
            <span className="font-semibold uppercase tracking-wide text-muted">Poids Réel vs Cible (%)</span>
            <span className="text-[11px] text-muted2">Cyan = réel · Violet = cible</span>
          </div>
          <div style={{ width: "100%", height: 175 }}>
            <ResponsiveContainer>
              <BarChart data={barLignes} margin={{ top: 4, right: 8, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                <XAxis dataKey="symbol" tick={{ fontSize: 10, fill: "var(--muted2)" }} />
                <YAxis tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} />
                <Tooltip
                  cursor={{ fill: "color-mix(in srgb, var(--fg) 7%, transparent)" }}
                  contentStyle={{ background: "var(--surface)", border: "1px solid var(--border2)", borderRadius: 10, fontSize: 12, color: "var(--fg)" }}
                  labelStyle={{ color: "var(--muted)", fontWeight: 600 }}
                  itemStyle={{ color: "var(--fg)" }}
                  formatter={(v: any, name: any) => [`${v} %`, name === "reel" ? "Détenu" : "Cible"]}
                />
                <Bar dataKey="reel" fill="var(--accent)" radius={[4, 4, 0, 0]} />
                <Bar dataKey="cible" fill="#a855f7" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* 3. Répartition sectorielle */}
      {barSecteurs.length > 0 && (
        <div className="card p-4">
          <div className="flex items-center justify-between text-xs mb-2">
            <span className="font-semibold uppercase tracking-wide text-muted">Exposition par secteur (%)</span>
            <span className="text-[11px] text-muted2">Réel vs Cible</span>
          </div>
          <div style={{ width: "100%", height: 175 }}>
            <ResponsiveContainer>
              <BarChart data={barSecteurs} layout="vertical" margin={{ top: 2, right: 12, left: 6, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 10, fill: "var(--muted2)" }} tickFormatter={(v) => `${v}%`} />
                <YAxis type="category" dataKey="secteur" tick={{ fontSize: 10, fill: "var(--muted)" }} width={100} />
                <Tooltip
                  cursor={{ fill: "color-mix(in srgb, var(--fg) 7%, transparent)" }}
                  contentStyle={{ background: "var(--surface)", border: "1px solid var(--border2)", borderRadius: 10, fontSize: 12, color: "var(--fg)" }}
                  labelStyle={{ color: "var(--muted)", fontWeight: 600 }}
                  itemStyle={{ color: "var(--fg)" }}
                  formatter={(v: any, name: any) => [`${v} %`, name === "reel" ? "Détenu" : "Cible"]}
                />
                <Bar dataKey="reel" fill="var(--accent)" radius={[0, 4, 4, 0]} />
                <Bar dataKey="cible" fill="#a855f7" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </section>
  );
}
