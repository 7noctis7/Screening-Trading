"use client";
import { useExecutionStatus } from "@/lib/api";

const pct = (x?: number | null, d = 1) => (x == null ? "—" : `${(x * 100).toFixed(d)}%`);
const usd = (x?: number | null) =>
  x == null ? "—" : `${Math.round(x).toLocaleString("fr-FR")} $`;

function Feu({ ok, warn }: { ok: boolean; warn?: boolean }) {
  const c = !ok ? "#ef4444" : warn ? "#f59e0b" : "#22c55e";
  return (
    <span
      className="inline-block w-2 h-2 rounded-full shrink-0"
      style={{ background: c, boxShadow: `0 0 8px ${c}` }}
      aria-hidden="true"
    />
  );
}

function Jauge({ ratio, color }: { ratio: number; color: string }) {
  const w = Math.max(0, Math.min(100, ratio * 100));
  return (
    <div className="h-1.5 w-full rounded-full overflow-hidden mt-1.5" style={{ background: "var(--surface3)" }}>
      <div className="h-full rounded-full gauge-fill" style={{ width: `${w}%`, background: color }} />
    </div>
  );
}

export function CockpitExecution({ compact = false }: { compact?: boolean }) {
  const { data } = useExecutionStatus();
  if (!data) return null;

  const m = data.marche ?? {};
  const cad = data.cadence ?? {};
  const gf = data.garde_fous ?? {};
  const ks = gf.kill_switch ?? {};
  const dj = gf.disjoncteur ?? {};
  const tv = gf.tv ?? {};
  const reg = gf.regime ?? {};
  const port = gf.portail ?? {};

  const portes = Object.values((reg.portes ?? {}) as Record<string, number>);
  const gross = portes.length ? portes.reduce((a, b) => a * Number(b), 1) : null;

  const ddRatio = ks.available && ks.limit
    ? Math.min(1, Math.abs(ks.drawdown ?? 0) / Math.abs(ks.limit))
    : 0;
  const expoRatio = port.max_exposition ? (port.exposition_pct ?? 0) / port.max_exposition : 0;
  const posRatio = port.max_positions ? (port.n_positions ?? 0) / port.max_positions : 0;

  const proch = m.prochaine_ouverture
    ? new Date(m.prochaine_ouverture).toLocaleString("fr-FR", {
        weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
      })
    : null;

  const cadenceTexte = !cad.disponible
    ? "Cadence : n/d"
    : cad.pret
      ? "Rebalancement prêt au prochain passage"
      : `Prochain rebalancement dans ${cad.seances_restantes} séance(s) (${cad.seances_ecoulees}/${cad.cadence_seances})`;

  return (
    <section className="card p-4 space-y-3 animate-fade-up">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-muted">
          <span>Cockpit d'exécution & Garde-fous</span>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-border bg-surfaceAlt">
            <Feu ok={true} warn={!m.ouvert} />
            <span>NYSE {m.ouvert ? "ouvert" : "fermé"}</span>
            {!m.ouvert && proch && <span className="text-muted2">· ouvre {proch}</span>}
          </span>
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border border-border bg-surfaceAlt mono">
            <Feu ok={true} warn={!cad.pret} />
            <span>{cadenceTexte}</span>
          </span>
        </div>
      </div>

      {!compact && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          {/* 1. Kill-switch drawdown */}
          <div className="rounded-lg border border-border p-3 bg-surfaceAlt">
            <div className="flex items-center justify-between gap-1 text-[11px] text-muted">
              <span>Kill-switch DD</span>
              <Feu ok={!ks.breach} warn={ddRatio > 0.7} />
            </div>
            <div className="mono text-sm font-semibold mt-1">
              {ks.available ? pct(ks.drawdown) : "n/d"}
              <span className="text-muted2 text-[11px] font-normal"> / {pct(ks.limit ?? -0.15, 0)}</span>
            </div>
            <Jauge ratio={ddRatio} color={ks.breach ? "#ef4444" : ddRatio > 0.7 ? "#f59e0b" : "#22c55e"} />
            <div className="text-[10px] text-muted2 mt-1">Fenêtre {ks.fenetre ?? 63} séances</div>
          </div>

          {/* 2. Disjoncteur jour */}
          <div className="rounded-lg border border-border p-3 bg-surfaceAlt">
            <div className="flex items-center justify-between gap-1 text-[11px] text-muted">
              <span>Disjoncteur jour</span>
              <Feu ok={!dj.verrouille} warn={Boolean(dj.verrouille && !dj.agit)} />
            </div>
            <div className="mono text-sm font-semibold mt-1">
              {dj.disponible ? usd(dj.variation_jour) : "n/d"}
            </div>
            <div className="text-[10px] text-muted2 mt-2">
              Seuil {dj.disponible ? usd(dj.limite) : "−3 %"} · {dj.agit ? "armé" : "observation"}
            </div>
          </div>

          {/* 3. Porte régime satellite */}
          <div className="rounded-lg border border-border p-3 bg-surfaceAlt">
            <div className="flex items-center justify-between gap-1 text-[11px] text-muted">
              <span>Porte satellite</span>
              <Feu ok={gross == null || gross > 0} warn={gross != null && gross > 0 && gross < 0.25} />
            </div>
            <div className="mono text-sm font-semibold mt-1">
              {gross == null ? "n/d" : `${(gross * 100).toFixed(1)} %`}
            </div>
            <Jauge
              ratio={gross ?? 0}
              color={gross === 0 ? "#ef4444" : (gross ?? 1) < 0.25 ? "#f59e0b" : "#22c55e"}
            />
            <div className="text-[10px] text-muted2 mt-1">DD-target × régime × ampleur</div>
          </div>

          {/* 4. Portail d'exposition */}
          <div className="rounded-lg border border-border p-3 bg-surfaceAlt">
            <div className="flex items-center justify-between gap-1 text-[11px] text-muted">
              <span>Exposition brute</span>
              <Feu ok={expoRatio <= 1} warn={expoRatio > 0.9} />
            </div>
            <div className="mono text-sm font-semibold mt-1">
              {pct(port.exposition_pct)}
              <span className="text-muted2 text-[11px] font-normal"> · {port.n_positions ?? 0}/{port.max_positions ?? 20} lig.</span>
            </div>
            <Jauge ratio={Math.max(expoRatio, posRatio)} color="var(--accent)" />
            <div className="text-[10px] text-muted2 mt-1">Sans levier · plancher {usd(port.min_position)}</div>
          </div>

          {/* 5. Alertes TradingView */}
          <div className="rounded-lg border border-border p-3 bg-surfaceAlt">
            <div className="flex items-center justify-between gap-1 text-[11px] text-muted">
              <span>Alertes TV</span>
              <Feu ok={!tv.veto} warn={(tv.reduce ?? 1) < 1} />
            </div>
            <div className="mono text-sm font-semibold mt-1">
              {tv.nb_alertes ?? 0} active(s)
            </div>
            <div className="text-[10px] text-muted2 mt-2">
              Facteur ×{(tv.reduce ?? 1).toFixed(2)} {tv.veto ? "· VETO" : "· nominal"}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
