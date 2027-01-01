"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { RankBadge } from "@/components/RankBadge";

export interface RankSelectorProps {
  value: string;
  onChange: (value: string) => void;
  className?: string;
}

interface RankOption {
  value: string;
  shortLabel: string;
  triggerLabel: string;
}

const ALL_OPTION: RankOption = {
  value: "ALL",
  shortLabel: "ALL RANKS",
  triggerLabel: "All Ranks",
};

const ELO_BRACKETS: RankOption[] = [
  { value: "IRON-SILVER", shortLabel: "IRON – SILVER", triggerLabel: "Iron – Silver" },
  { value: "GOLD-PLATINUM", shortLabel: "GOLD – PLAT", triggerLabel: "Gold – Plat" },
  { value: "EMERALD+", shortLabel: "EMERALD+", triggerLabel: "Emerald+" },
];

const CUMULATIVE_TIERS: RankOption[] = [
  { value: "GOLD+", shortLabel: "GOLD+", triggerLabel: "Gold+" },
  { value: "PLATINUM+", shortLabel: "PLATINUM+", triggerLabel: "Platinum+" },
  { value: "DIAMOND+", shortLabel: "DIAMOND+", triggerLabel: "Diamond+" },
];

const ALL_OPTIONS: RankOption[] = [ALL_OPTION, ...ELO_BRACKETS, ...CUMULATIVE_TIERS];

function RankTile({
  option,
  active,
  onSelect,
}: {
  option: RankOption;
  active: boolean;
  onSelect: (value: string) => void;
}) {
  return (
    <button
      type="button"
      role="option"
      aria-selected={active}
      onClick={() => onSelect(option.value)}
      className={`group flex flex-col items-center justify-center gap-1 rounded-lg px-1.5 py-2 transition-all cursor-pointer ${
        active
          ? "bg-emerald-500/15 ring-1 ring-emerald-400/40"
          : "hover:bg-white/[0.06]"
      }`}
    >
      <RankBadge
        tier={option.value}
        size={40}
        className="transition-transform group-hover:scale-105"
      />
      <span
        className={`text-[9.5px] font-semibold uppercase tracking-wide whitespace-nowrap ${
          active ? "text-emerald-300" : "text-zinc-300 group-hover:text-white"
        }`}
      >
        {option.shortLabel}
      </span>
    </button>
  );
}

export function RankSelector({ value, onChange, className = "" }: RankSelectorProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  const selected =
    ALL_OPTIONS.find((r) => r.value.toUpperCase() === value.toUpperCase()) ?? ALL_OPTION;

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

  const handleSelect = (nextValue: string) => {
    onChange(nextValue);
    setOpen(false);
  };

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
          className="absolute left-0 top-[calc(100%+8px)] z-50 w-[min(324px,calc(100vw-24px))] rounded-xl border border-white/[0.12] bg-[#0d1017] p-2.5 shadow-2xl shadow-black/85"
        >
          <button
            type="button"
            role="option"
            aria-selected={ALL_OPTION.value === value.toUpperCase()}
            onClick={() => handleSelect(ALL_OPTION.value)}
            className={`group flex w-full items-center gap-3 rounded-lg px-2.5 py-2 text-left transition-all cursor-pointer ${
              ALL_OPTION.value === value.toUpperCase()
                ? "bg-emerald-500/15 ring-1 ring-emerald-400/40"
                : "hover:bg-white/[0.06]"
            }`}
          >
            <RankBadge
              tier={ALL_OPTION.value}
              size={34}
              className="transition-transform group-hover:scale-105"
            />
            <div className="flex flex-col">
              <span
                className={`text-xs font-semibold ${
                  ALL_OPTION.value === value.toUpperCase()
                    ? "text-emerald-300"
                    : "text-zinc-100 group-hover:text-white"
                }`}
              >
                All Ranks
              </span>
              <span className="text-[10.5px] text-zinc-400">
                All tiers · largest sample
              </span>
            </div>
          </button>

          <div className="mt-2.5">
            <div className="mb-1.5 px-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Elo Brackets
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              {ELO_BRACKETS.map((option) => (
                <RankTile
                  key={option.value}
                  option={option}
                  active={option.value === value.toUpperCase()}
                  onSelect={handleSelect}
                />
              ))}
            </div>
          </div>

          <div className="mt-2.5">
            <div className="mb-1.5 px-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Cumulative
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              {CUMULATIVE_TIERS.map((option) => (
                <RankTile
                  key={option.value}
                  option={option}
                  active={option.value === value.toUpperCase()}
                  onSelect={handleSelect}
                />
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
