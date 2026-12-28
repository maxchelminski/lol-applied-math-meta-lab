"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { RankBadge } from "@/components/RankBadge";

export interface RankSelectorProps {
  value: string;
  onChange: (value: string) => void;
  className?: string;
}

const RANK_GRID: { value: string; shortLabel: string; triggerLabel: string }[] = [
  { value: "ALL", shortLabel: "ALL RANKS", triggerLabel: "All Ranks" },
  { value: "CHALLENGER", shortLabel: "CHALLENGER", triggerLabel: "Challenger" },
  { value: "GRANDMASTER", shortLabel: "G.MASTER", triggerLabel: "Grandmaster" },
  { value: "MASTER", shortLabel: "MASTER", triggerLabel: "Master" },

  { value: "MASTER+", shortLabel: "MASTER+", triggerLabel: "Master+" },
  { value: "DIAMOND", shortLabel: "DIAMOND", triggerLabel: "Diamond" },
  { value: "DIAMOND+", shortLabel: "DIAMOND+", triggerLabel: "Diamond+" },
  { value: "EMERALD", shortLabel: "EMERALD", triggerLabel: "Emerald" },

  { value: "EMERALD+", shortLabel: "EMERALD+", triggerLabel: "Emerald+" },
  { value: "PLATINUM", shortLabel: "PLATINUM", triggerLabel: "Platinum" },
  { value: "PLATINUM+", shortLabel: "PLATINUM+", triggerLabel: "Platinum+" },
  { value: "GOLD", shortLabel: "GOLD", triggerLabel: "Gold" },

  { value: "GOLD+", shortLabel: "GOLD+", triggerLabel: "Gold+" },
  { value: "SILVER", shortLabel: "SILVER", triggerLabel: "Silver" },
  { value: "BRONZE", shortLabel: "BRONZE", triggerLabel: "Bronze" },
  { value: "IRON", shortLabel: "IRON", triggerLabel: "Iron" },
];

export function RankSelector({ value, onChange, className = "" }: RankSelectorProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  const selected =
    RANK_GRID.find((r) => r.value.toUpperCase() === value.toUpperCase()) ?? {
      value: "ALL",
      shortLabel: "ALL RANKS",
      triggerLabel: "All Ranks",
    };

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
        className={`inline-flex h-8 min-w-[146px] items-center justify-between gap-2 rounded-lg bg-[#0e1118] px-2.5 text-xs font-medium ring-1 transition-all cursor-pointer ${
          open
            ? "bg-[#141824] text-white ring-emerald-400/50"
            : "text-zinc-200 ring-white/[0.08] hover:bg-[#141824] hover:ring-white/[0.16]"
        }`}
      >
        <span className="flex items-center gap-2 truncate">
          <RankBadge tier={selected.value} size={20} />
          <span className="truncate">{selected.triggerLabel}</span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-zinc-400 transition-transform ${
            open ? "rotate-180 text-zinc-200" : ""
          }`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          className="absolute left-0 top-[calc(100%+8px)] z-50 w-[348px] rounded-xl border border-white/[0.12] bg-[#0d1017] p-2.5 shadow-2xl shadow-black/85"
        >
          <div className="grid grid-cols-4 gap-1.5">
            {RANK_GRID.map((rank) => {
              const active = rank.value.toUpperCase() === value.toUpperCase();
              return (
                <button
                  key={rank.value}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => {
                    onChange(rank.value);
                    setOpen(false);
                  }}
                  className={`group flex flex-col items-center justify-center gap-1 rounded-lg px-1 py-2 transition-all cursor-pointer ${
                    active
                      ? "bg-emerald-500/15 ring-1 ring-emerald-400/40"
                      : "hover:bg-white/[0.06]"
                  }`}
                >
                  <RankBadge
                    tier={rank.value}
                    size={42}
                    className="transition-transform group-hover:scale-105"
                  />
                  <span
                    className={`text-[9.5px] font-semibold uppercase tracking-wide whitespace-nowrap ${
                      active ? "text-emerald-300" : "text-zinc-300 group-hover:text-white"
                    }`}
                  >
                    {rank.shortLabel}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
