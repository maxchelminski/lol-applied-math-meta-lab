"use client";

export function Sparkline({
  values,
  shape,
  width = 68,
  height = 22,
}: {
  values: number[];
  shape: string;
  width?: number;
  height?: number;
}) {
  if (!values || values.length < 2) {
    return <span className="text-[11px] text-zinc-600">—</span>;
  }

  const min = Math.min(...values, -0.4);
  const max = Math.max(...values, 0.4);
  const range = Math.max(max - min, 0.01);
  const pad = 2;

  const pts = values.map((v, i) => {
    const x = pad + (i / (values.length - 1)) * (width - pad * 2);
    const y = pad + (1 - (v - min) / range) * (height - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  const zeroY = pad + (1 - (0 - min) / range) * (height - pad * 2);

  const color =
    shape === "Rising"
      ? "#34d399"
      : shape === "Falling"
      ? "#fb7185"
      : shape === "U-Shaped"
      ? "#38bdf8"
      : shape === "Inverted-U"
      ? "#fbbf24"
      : "#94a3b8";

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="overflow-visible">
      <line
        x1={pad}
        y1={zeroY}
        x2={width - pad}
        y2={zeroY}
        stroke="rgba(255,255,255,0.12)"
        strokeDasharray="2 2"
        strokeWidth={1}
      />
      <polyline
        fill="none"
        stroke={color}
        strokeWidth={1.75}
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts.join(" ")}
      />
    </svg>
  );
}
