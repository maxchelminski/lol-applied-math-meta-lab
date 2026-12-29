export const SCALING_LABELS: Record<string, string> = {
  Rising: "Scales Late",
  Falling: "Early Dominant",
  "U-Shaped": "Early + Late",
  "Inverted-U": "Mid-Game Spike",
  Flat: "Consistent",
};

export function formatScalingLabel(shape: string): string {
  return SCALING_LABELS[shape] ?? shape;
}

export function formatRole(role: string): string {
  const upper = role.toUpperCase();
  if (upper === "SUPPORT") return "SUP";
  if (upper === "JUNGLE") return "JNG";
  return upper;
}

export function formatBlindPickTier(score: number): { label: string; cls: string } {
  if (score >= 70) return { label: "Very Safe", cls: "text-emerald-400" };
  if (score >= 45) return { label: "Balanced", cls: "text-zinc-200" };
  return { label: "Situational", cls: "text-amber-300" };
}

export function formatTeamFitTier(score: number): { label: string; cls: string } {
  if (score >= 70) return { label: "Fits Most Comps", cls: "text-indigo-300" };
  if (score >= 40) return { label: "Average Fit", cls: "text-zinc-200" };
  return { label: "Niche Comps", cls: "text-zinc-400" };
}

export const ROLE_LIST = ["TOP", "JUNGLE", "MID", "BOT", "SUPPORT"] as const;
