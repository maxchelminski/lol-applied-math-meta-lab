"use client";

export interface RankBadgeProps {
  tier: string;
  size?: number;
  className?: string;
}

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

type BadgeSpec =
  | { kind: "all" }
  | { kind: "single"; key: string }
  | { kind: "range"; low: string; high: string };

function normalizeSingleKey(raw: string): string | null {
  const stripped = raw.endsWith("+") ? raw.slice(0, -1).toLowerCase() : raw.toLowerCase();
  if (stripped === "g.master") return "grandmaster";
  return VALID_TIERS.has(stripped) ? stripped : null;
}

function parseBadgeSpec(tier: string): BadgeSpec {
  const upper = tier.toUpperCase();
  if (upper === "ALL" || upper === "ALL RANKS") {
    return { kind: "all" };
  }
  const parts = upper.split("-");
  if (parts.length === 2 && parts[0] !== undefined && parts[1] !== undefined) {
    const low = normalizeSingleKey(parts[0]);
    const high = normalizeSingleKey(parts[1]);
    if (low !== null && high !== null) {
      return { kind: "range", low, high };
    }
  }
  return { kind: "single", key: normalizeSingleKey(upper) ?? "gold" };
}

export function RankBadge({ tier, size = 40, className = "" }: RankBadgeProps) {
  const spec = parseBadgeSpec(tier);

  switch (spec.kind) {
    case "all":
      return (
        <span
          className={`relative inline-flex shrink-0 items-center justify-center ${className}`}
          style={{ width: size, height: size }}
        >
          <img
            src="/ranks/challenger.png"
            alt={tier}
            draggable={false}
            className="h-full w-full select-none object-contain"
            style={{
              filter:
                "hue-rotate(25deg) saturate(1.45) contrast(1.08) drop-shadow(0 0 6px rgba(129,140,248,0.45))",
            }}
          />
        </span>
      );
    case "range": {
      const lowSize = Math.round(size * 0.72);
      const highSize = Math.round(size * 0.76);
      return (
        <span
          className={`relative inline-flex shrink-0 ${className}`}
          style={{ width: size, height: size }}
        >
          <img
            src={`/ranks/${spec.low}.png`}
            alt={spec.low}
            draggable={false}
            className="absolute left-0 top-0 select-none object-contain opacity-85"
            style={{ width: lowSize, height: lowSize }}
          />
          <img
            src={`/ranks/${spec.high}.png`}
            alt={spec.high}
            draggable={false}
            className="absolute bottom-0 right-0 select-none object-contain drop-shadow-[0_2px_4px_rgba(0,0,0,0.85)]"
            style={{ width: highSize, height: highSize }}
          />
        </span>
      );
    }
    case "single":
      return (
        <span
          className={`relative inline-flex shrink-0 items-center justify-center ${className}`}
          style={{ width: size, height: size }}
        >
          <img
            src={`/ranks/${spec.key}.png`}
            alt={tier}
            draggable={false}
            className="h-full w-full select-none object-contain"
          />
        </span>
      );
    default: {
      const exhaustive: never = spec;
      return exhaustive;
    }
  }
}
