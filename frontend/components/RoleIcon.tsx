"use client";

export interface RoleIconProps {
  role: string;
  size?: number;
  className?: string;
}

const BRIGHT = "#d4d4d8";
const MUTED = "#52525b";

export function RoleIcon({ role, size = 20, className }: RoleIconProps) {
  const key = role.toUpperCase();
  if (key === "TOP") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
        <path d="M3 3h16l-3 3H6v10l-3 3V3z" fill={BRIGHT} />
        <path d="M21 21H5l3-3h10V8l3-3v16z" fill={MUTED} />
        <rect x="9" y="9" width="6" height="6" fill={MUTED} />
      </svg>
    );
  }
  if (key === "JUNGLE") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
        <path d="M12.2 21c-.5-4.8-1.1-9.6.8-15 .6 3 1.2 5.4 1.6 7.5 1-2.5 2.4-5.1 4.2-7.1-.8 4.4-1.8 9.2-4.3 14.6h-2.3z" fill={BRIGHT} />
        <path d="M10.1 21C7.6 15.6 6.2 10.6 5.2 6.4c2.1 2.2 3.7 4.7 4.7 7.6.2-2.6.6-5.2 1.2-7.9.4 4.8.4 9.7-.2 14.9h-.8z" fill={BRIGHT} />
      </svg>
    );
  }
  if (key === "MID") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
        <path d="M3 3h12l-3 3H6v6l-3 3V3z" fill={MUTED} />
        <path d="M21 21H9l3-3h6v-6l3-3v12z" fill={MUTED} />
        <path d="M18.5 3H21v2.5L5.5 21H3v-2.5L18.5 3z" fill={BRIGHT} />
      </svg>
    );
  }
  if (key === "BOT" || key === "BOTTOM" || key === "ADC") {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
        <path d="M3 3h16l-3 3H6v10l-3 3V3z" fill={MUTED} />
        <path d="M21 21H5l3-3h10V8l3-3v16z" fill={BRIGHT} />
        <rect x="9" y="9" width="6" height="6" fill={MUTED} />
      </svg>
    );
  }
  // SUPPORT
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
      <path d="M9.5 4.5h5L12 7.5 9.5 4.5z" fill={BRIGHT} />
      <path d="M10.2 9h3.6l-.8 9.2-1 2.3-1-2.3L10.2 9z" fill={BRIGHT} />
      <path d="M2 7.5h6.5l1.5 2.3H6.2l1.2 1.8H4.6l2.3 2.7-1.6-.6C3.5 12.6 2.5 10.3 2 7.5z" fill={BRIGHT} />
      <path d="M22 7.5h-6.5L14 9.8h3.8l-1.2 1.8h2.8l-2.3 2.7 1.6-.6c1.8-1.1 2.8-3.4 3.3-6.2z" fill={BRIGHT} />
    </svg>
  );
}
