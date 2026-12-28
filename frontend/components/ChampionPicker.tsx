"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronDown, Search, X } from "lucide-react";

export interface ChampionPickerItem {
  champion_id: number;
  name: string;
  icon_url: string;
  role?: string;
}

export interface ChampionPickerProps {
  champions: ChampionPickerItem[];
  value?: number;
  onSelect: (championId: number) => void;
  placeholder?: string;
  className?: string;
  excludeIds?: number[];
}

function formatRole(role?: string): string {
  if (!role) return "";
  const up = role.toUpperCase();
  if (up === "SUPPORT") return "SUP";
  if (up === "JUNGLE") return "JNG";
  return up;
}

export function ChampionPicker({
  champions,
  value,
  onSelect,
  placeholder = "Select champion…",
  className = "",
  excludeIds,
}: ChampionPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    const t = requestAnimationFrame(() => inputRef.current?.focus());
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
        setQuery("");
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setQuery("");
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      cancelAnimationFrame(t);
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const selected = useMemo(
    () => champions.find((c) => c.champion_id === value),
    [champions, value]
  );

  const filtered = useMemo(() => {
    const excluded = new Set(excludeIds ?? []);
    const q = query.trim().toLowerCase();
    return champions.filter((c) => {
      if (excluded.has(c.champion_id)) return false;
      if (!q) return true;
      return (
        c.name.toLowerCase().includes(q) ||
        (c.role ?? "").toLowerCase().includes(q)
      );
    });
  }, [champions, excludeIds, query]);

  return (
    <div ref={rootRef} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`flex h-9 w-full items-center justify-between gap-2 rounded-lg bg-[#0e1118] px-2.5 text-left text-xs ring-1 transition-all cursor-pointer ${
          open
            ? "bg-[#141824] text-white ring-indigo-400/50"
            : "text-zinc-200 ring-white/[0.08] hover:bg-[#141824] hover:ring-white/[0.16]"
        }`}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        <span className="flex min-w-0 items-center gap-2">
          {selected ? (
            <>
              {selected.icon_url ? (
                <img
                  src={selected.icon_url}
                  alt={selected.name}
                  className="h-5 w-5 shrink-0 rounded-[4px] object-cover ring-1 ring-white/15"
                />
              ) : (
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-[4px] bg-white/[0.06] text-[10px] font-semibold text-zinc-400">
                  {selected.name.slice(0, 1)}
                </span>
              )}
              <span className="truncate font-medium text-zinc-100">
                {selected.name}
              </span>
              {selected.role && (
                <span className="shrink-0 rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                  {formatRole(selected.role)}
                </span>
              )}
            </>
          ) : (
            <span className="truncate text-zinc-500">{placeholder}</span>
          )}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-zinc-400 transition-transform duration-150 ${
            open ? "rotate-180 text-zinc-200" : ""
          }`}
        />
      </button>

      {open && (
        <div className="absolute left-0 top-[calc(100%+6px)] z-50 w-full min-w-[240px] overflow-hidden rounded-xl border border-white/[0.1] bg-[#0e1118]/98 shadow-2xl shadow-black/60 backdrop-blur-xl">
          <div className="flex items-center gap-2 border-b border-white/[0.07] px-2.5 py-2">
            <Search className="h-3.5 w-3.5 shrink-0 text-zinc-500" />
            <input
              ref={inputRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search champion…"
              className="w-full bg-transparent text-xs text-zinc-100 placeholder:text-zinc-500 outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="text-zinc-500 hover:text-zinc-300 cursor-pointer"
                aria-label="Clear search"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>

          <div role="listbox" className="max-h-[260px] overflow-y-auto lol-scroll p-1">
            {filtered.length === 0 ? (
              <div className="px-3 py-5 text-center text-xs text-zinc-500">
                No champions found
              </div>
            ) : (
              filtered.map((champ) => {
                const isSelected = champ.champion_id === value;
                return (
                  <button
                    key={champ.champion_id}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    onClick={() => {
                      onSelect(champ.champion_id);
                      setOpen(false);
                      setQuery("");
                    }}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-xs transition-colors cursor-pointer ${
                      isSelected
                        ? "bg-white/[0.08] text-white"
                        : "text-zinc-300 hover:bg-white/[0.05] hover:text-white"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      {champ.icon_url ? (
                        <img
                          src={champ.icon_url}
                          alt={champ.name}
                          className="h-6 w-6 shrink-0 rounded-[4px] object-cover ring-1 ring-white/10"
                        />
                      ) : (
                        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-[4px] bg-white/[0.06] text-[10px] font-semibold text-zinc-400">
                          {champ.name.slice(0, 1)}
                        </span>
                      )}
                      <span className="truncate font-medium">{champ.name}</span>
                    </span>
                    <span className="flex shrink-0 items-center gap-1.5">
                      {champ.role && (
                        <span className="rounded bg-white/[0.05] px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                          {formatRole(champ.role)}
                        </span>
                      )}
                      {isSelected && <Check className="h-3.5 w-3.5 text-emerald-400" />}
                    </span>
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
