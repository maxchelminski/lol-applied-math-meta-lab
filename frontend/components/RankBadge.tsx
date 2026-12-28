"use client";

export interface RankBadgeProps {
  tier: string;
  size?: number;
  className?: string;
}

const CDRAGON_BASE =
  "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-shared-components/global/default";

const VALID_TIERS = new Set([
  "iron",
  "bronze",
  "silver",
  "gold",
  "platinum",
  "emerald",
  "diamond",
  "master",
  "grandmaster",
  "challenger",
]);

function normalizeBaseTier(tier: string): { key: string; isAll: boolean; isPlus: boolean } {
  const upper = tier.toUpperCase();
  if (upper === "ALL" || upper === "ALL RANKS") {
    return { key: "challenger", isAll: true, isPlus: false };
  }
  const isPlus = upper.endsWith("+");
  const stripped = isPlus ? upper.slice(0, -1).toLowerCase() : upper.toLowerCase();
  if (stripped === "g.master") {
    return { key: "grandmaster", isAll: false, isPlus };
  }
  if (VALID_TIERS.has(stripped)) {
    return { key: stripped, isAll: false, isPlus };
  }
  return { key: "gold", isAll: false, isPlus };
}

export function RankBadge({ tier, size = 40, className = "" }: RankBadgeProps) {
  const { key, isAll } = normalizeBaseTier(tier);
  const src = `${CDRAGON_BASE}/${key}.png`;

  return (
    <span
      className={`relative inline-flex shrink-0 items-center justify-center ${className}`}
      style={{ width: size, height: size }}
    >
      <img
        src={src}
        alt={tier}
        draggable={false}
        className="h-full w-full select-none object-contain"
        style={
          isAll
            ? {
                filter:
                  "hue-rotate(25deg) saturate(1.45) contrast(1.08) drop-shadow(0 0 6px rgba(129,140,248,0.45))",
              }
            : undefined
        }
      />
    </span>
  );
}
