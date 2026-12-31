"use client";

export interface RoleIconProps {
  role: string;
  size?: number;
  className?: string;
}

const ROLE_ICON_URLS: Record<string, string> = {
  ALL: "/roles/fill.png",
  FILL: "/roles/fill.png",
  TOP: "/roles/top.png",
  JUNGLE: "/roles/jungle.png",
  MID: "/roles/mid.png",
  MIDDLE: "/roles/mid.png",
  BOT: "/roles/bot.png",
  BOTTOM: "/roles/bot.png",
  ADC: "/roles/bot.png",
  SUPPORT: "/roles/support.png",
  UTILITY: "/roles/support.png",
};

export function RoleIcon({ role, size = 20, className }: RoleIconProps) {
  const key = role.toUpperCase();
  const src = ROLE_ICON_URLS[key] ?? "/roles/mid.png";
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
