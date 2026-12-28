export function BrandIcon({ size = 28, className = "" }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="lml-bg" x1="0" y1="0" x2="64" y2="64" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#111827" />
          <stop offset="100%" stopColor="#07090e" />
        </linearGradient>
        <linearGradient id="lml-gold" x1="16" y1="8" x2="48" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#fde68a" />
          <stop offset="48%" stopColor="#d97706" />
          <stop offset="100%" stopColor="#92400e" />
        </linearGradient>
        <linearGradient id="lml-gem" x1="32" y1="15" x2="32" y2="49" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#6ee7b7" />
          <stop offset="50%" stopColor="#10b981" />
          <stop offset="100%" stopColor="#047857" />
        </linearGradient>
        <linearGradient id="lml-shine" x1="22" y1="18" x2="42" y2="34" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#ffffff" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#ffffff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="14" fill="url(#lml-bg)" />
      <rect
        x="1.5"
        y="1.5"
        width="61"
        height="61"
        rx="12.5"
        stroke="#d97706"
        strokeOpacity="0.35"
        strokeWidth="1.5"
      />
      <path
        d="M32 7L51 16.5L47 41.5L32 57L17 41.5L13 16.5L32 7Z"
        fill="#0d1320"
        stroke="url(#lml-gold)"
        strokeWidth="2.75"
        strokeLinejoin="round"
      />
      <path d="M32 14L43 32L32 50L21 32L32 14Z" fill="url(#lml-gem)" />
      <path d="M32 14L43 32L32 32L32 14Z" fill="url(#lml-shine)" />
      <path d="M32 14L21 32L32 32L32 14Z" fill="#059669" fillOpacity="0.25" />
      <path d="M32 50L21 32L32 32L32 50Z" fill="#064e3b" fillOpacity="0.45" />
      <path
        d="M32 23L37.5 32L32 41L26.5 32L32 23Z"
        fill="#0a0c10"
        fillOpacity="0.5"
        stroke="#fde68a"
        strokeOpacity="0.75"
        strokeWidth="1.25"
      />
      <circle cx="32" cy="32" r="2.2" fill="#a7f3d0" />
      <path
        d="M13 16.5L21 20M51 16.5L43 20"
        stroke="#fde68a"
        strokeOpacity="0.5"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}
