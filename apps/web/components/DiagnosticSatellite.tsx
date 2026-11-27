"use client";

type Etape = { etape?: string; detail?: string };
type PresetDiag = {
  etapes?: Etape[];
  portes?: Record<string, number>;
  arret?: string | null;
  bloque?: boolean;
};

export function DiagnosticSatellite({
  diag,
  compact = false,
}: {
  diag?: PresetDiag | null;
  compact?: boolean;
}) {
  if (!diag || (!diag.etapes?.length && !diag.arret && !diag.portes)) return null;
  const portes = Object.entries(diag.portes ?? {});
  const gross = portes.reduce((acc, [, v]) => acc * Number(v), 1);
  const bloque = Boolean(diag.bloque || diag.arret || (portes.length > 0 && gross <= 0));
  if (compact && !bloque) return null;

  const border = bloque ? "#ef4444" : gross < 0.25 ? "#f59e0b" : "var(--border)";
  const badgeColor = bloque ? "#ef4444" : gross < 0.25 ? "#f59e0b" : "#22c55e";
  const badgeText = bloque ? "BLOQUÉ (0 %)" : `${(gross * 100).toFixed(1)} % exposé`;

  return (
    <section className="card p-4 space-y-2" style={{ borderColor: border }}>
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-muted">
          Diagnostic du satellite actions
        </h2>
        <span
          className="text-[11px] mono px-2 py-0.5 rounded-full font-medium"
          style={{ background: `color-mix(in srgb, ${badgeColor} 16%, transparent)`, color: badgeColor }}
        >
          {badgeText}
        </span>
      </div>

      {portes.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-xs mono">
          {portes.map(([k, v], idx) => (
            <span key={k} className="inline-flex items-center gap-1.5">
              {idx > 0 && <span className="text-muted2">×</span>}
              <span className="px-2 py-0.5 rounded border border-border bg-surfaceAlt">
                {k} <b>{Number(v).toFixed(3)}</b>
              </span>
            </span>
          ))}
          <span className="text-muted2">=</span>
          <b style={{ color: badgeColor }}>{(gross * 100).toFixed(1)} %</b>
        </div>
      )}

      {diag.arret && (
        <p className="text-xs font-medium" style={{ color: "#ef4444" }}>
          ⛔ Arrêt : {diag.arret}
        </p>
      )}

      {diag.etapes && diag.etapes.length > 0 && (
        <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1 text-xs pt-1 border-t border-border">
          {diag.etapes.map((e, i) => (
            <div key={`${e.etape ?? i}-${i}`} className="flex gap-2">
              <dt className="text-muted shrink-0">{e.etape} :</dt>
              <dd className="text-fg mono truncate" title={e.detail}>{e.detail}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
