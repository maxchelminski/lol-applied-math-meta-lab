"use client";

export interface RoleIconProps {
  role: string;
  size?: number;
  className?: string;
}

const CDRAGON_POSITIONS_BASE =
  "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-clash/global/default/assets/images/position-selector/positions";

const ROLE_ICON_URLS: Record<string, string> = {
  ALL: `${CDRAGON_POSITIONS_BASE}/icon-position-fill.png`,
  FILL: `${CDRAGON_POSITIONS_BASE}/icon-position-fill.png`,
  TOP: `${CDRAGON_POSITIONS_BASE}/icon-position-top.png`,
  JUNGLE: `${CDRAGON_POSITIONS_BASE}/icon-position-jungle.png`,
  MID: `${CDRAGON_POSITIONS_BASE}/icon-position-middle.png`,
  MIDDLE: `${CDRAGON_POSITIONS_BASE}/icon-position-middle.png`,
  BOT: `${CDRAGON_POSITIONS_BASE}/icon-position-bottom.png`,
  BOTTOM: `${CDRAGON_POSITIONS_BASE}/icon-position-bottom.png`,
  ADC: `${CDRAGON_POSITIONS_BASE}/icon-position-bottom.png`,
  SUPPORT: `${CDRAGON_POSITIONS_BASE}/icon-position-utility.png`,
  UTILITY: `${CDRAGON_POSITIONS_BASE}/icon-position-utility.png`,
};

export function RoleIcon({ role, size = 20, className }: RoleIconProps) {
  const key = role.toUpperCase();
  const src = ROLE_ICON_URLS[key] ?? `${CDRAGON_POSITIONS_BASE}/icon-position-middle.png`;
  return (
    <img
      src={src}
      alt={key}
      width={size}
      height={size}
      style={{ width: size, height: size }}
      className={`object-contain opacity-90 ${className ?? ""}`}
    />
  );
}
