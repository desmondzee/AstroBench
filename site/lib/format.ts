/** Estimated API-equivalent cost, or a dash when unknown. */
export function formatCost(usd: number | null | undefined): string {
  return usd == null ? "—" : `$${usd.toFixed(2)}`;
}

/** Active agent time: `41 min`, `1 h 30 min`. */
export function formatDuration(seconds: number | undefined): string {
  if (seconds == null) return "—";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** "California Nebula (NGC 1499)" -> "California Nebula": the catalogue number is in the title. */
export const shortName = (name: string) => name.replace(/\s*\([^)]*\)\s*$/, "");
