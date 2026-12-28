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

export const ROLE_LIST = ["TOP", "JUNGLE", "MID", "BOT", "SUPPORT"] as const;
