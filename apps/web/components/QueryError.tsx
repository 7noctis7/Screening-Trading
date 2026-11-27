"use client";

export function QueryError({
  error,
  onRetry,
  quoi = "les données",
}: {
  error: unknown;
  onRetry?: () => void;
  quoi?: string;
}) {
  const detail = error instanceof Error ? error.message : String(error ?? "erreur réseau");
  return (
    <main className="max-w-3xl mx-auto p-6">
      <section className="card p-5 space-y-2" role="alert" style={{ borderColor: "#ef4444" }}>
        <h2 className="text-sm font-semibold">Impossible de charger {quoi}</h2>
        <p className="text-xs text-muted">
          L'API locale ne répond pas ou a expiré. Vérifiez que le serveur tourne (<code>make start</code> ou{" "}
          <code>make up</code>).
        </p>
        <p className="text-[11px] mono text-muted2">{detail}</p>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="mt-2 px-3 py-1.5 text-xs rounded-md border border-border hover:bg-surfaceAlt transition-colors"
          >
            Réessayer
          </button>
        )}
      </section>
    </main>
  );
}
