"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";

export interface SelectMenuOption {
  value: string;
  label: string;
  icon?: React.ReactNode;
}

export interface SelectMenuProps {
  value: string;
  options: SelectMenuOption[];
  onChange: (val: string) => void;
  label?: string;
  className?: string;
}

export function SelectMenu({
  value,
  options,
  onChange,
  label,
  className = "",
}: SelectMenuProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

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

  const activeOption = options.find((o) => o.value === value);

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex h-8 w-full items-center justify-between gap-2 rounded-lg bg-[#0e1118] px-3 text-xs font-medium ring-1 transition-all cursor-pointer ${
          open
            ? "bg-[#141824] text-white ring-indigo-400/50"
            : "text-zinc-200 ring-white/[0.08] hover:bg-[#141824] hover:ring-white/[0.16]"
        }`}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span className="flex items-center gap-2 truncate">
          {label && <span className="text-zinc-500 font-normal">{label}</span>}
          {activeOption?.icon && (
            <span className="flex shrink-0 items-center">{activeOption.icon}</span>
          )}
          <span className="truncate">{activeOption?.label ?? value}</span>
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-zinc-400 transition-transform duration-150 ${
            open ? "rotate-180 text-zinc-200" : ""
          }`}
        />
      </button>

      {open && (
        <div
          role="listbox"
          className="absolute left-0 top-[calc(100%+6px)] z-50 min-w-[168px] max-h-[280px] overflow-y-auto lol-scroll rounded-xl border border-white/[0.1] bg-[#0e1118]/98 p-1 shadow-2xl shadow-black/60 backdrop-blur-xl"
        >
          {options.map((opt) => {
            const isSelected = opt.value === value;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={isSelected}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`flex w-full items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 text-left text-xs transition-colors cursor-pointer ${
                  isSelected
                    ? "bg-white/[0.08] font-medium text-white"
                    : "text-zinc-300 hover:bg-white/[0.05] hover:text-white"
                }`}
              >
                <span className="flex items-center gap-2 truncate">
                  {opt.icon && (
                    <span className="flex shrink-0 items-center">{opt.icon}</span>
                  )}
                  <span className="truncate">{opt.label}</span>
                </span>
                {isSelected && (
                  <Check className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
