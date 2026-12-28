"use client";

import { useMemo, useRef, useState } from "react";
import { Check, Loader2, X } from "lucide-react";
import type { ItemSlotRow, ItemWPA } from "@/lib/api";

export interface ItemWPATableProps {
  slots: ItemSlotRow[];
  context?: string;
  onContextChange?: (ctx: string) => void;
  showContextBar?: boolean;
  title?: string;
  subtitle?: string;
  selectedItems?: Record<number, number>;
  onToggleItem?: (slotIndex: number, itemId: number) => void;
  onClearSelected?: () => void;
  loading?: boolean;
  conditionedMatches?: number | null;
}

const CONTEXT_OPTIONS: { value: string; label: string }[] = [
  { value: "all", label: "All" },
  { value: "ahead", label: "Ahead" },
  { value: "behind", label: "Behind" },
  { value: "vs_tank", label: "Vs Tank" },
  { value: "vs_ap", label: "Vs AP" },
  { value: "vs_healing", label: "Vs Healing" },
];

// Display order: Start at top, then Item 1, Boots, Item 2..5
const SLOT_ORDER = [0, 2, 1, 3, 4, 5, 6];

function wpaColorClass(wpa: number): string {
  if (wpa >= 1.0) return "text-emerald-400";
  if (wpa > 0) return "text-emerald-300/90";
  if (wpa <= -1.0) return "text-rose-400";
  if (wpa < 0) return "text-rose-300/90";
  return "text-zinc-400";
}

function formatWPA(val: number): string {
  if (val > 0) return `+${val.toFixed(2)}`;
  if (val < 0) return val.toFixed(2);
  return "0.00";
}

function renderSlotTitle(slotIndex: number, fallbackLabel: string) {
  if (slotIndex === 0) {
    return <span className="text-[12px] font-semibold text-zinc-200">Start</span>;
  }
  if (slotIndex === 1) {
    return <span className="text-[12px] font-semibold text-zinc-200">Boots</span>;
  }
  if (slotIndex >= 2 && slotIndex <= 6) {
    const num = slotIndex - 1;
    return (
      <div className="flex flex-col items-center leading-tight">
        <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
          Item
        </span>
        <span className="text-[16px] font-bold text-zinc-100">{num}</span>
      </div>
    );
  }
  return (
    <span className="text-[11px] font-semibold text-zinc-200">{fallbackLabel}</span>
  );
}

interface HoveredState {
  item: ItemWPA;
  slotLabel: string;
  x: number;
  y: number;
}

export function ItemWPATable({
  slots,
  context = "all",
  onContextChange,
  showContextBar = true,
  title = "Item Build Matrix",
  subtitle = "Causal Win Probability Added (WPA) per completed slot",
  selectedItems,
  onToggleItem,
  onClearSelected,
  loading = false,
  conditionedMatches = null,
}: ItemWPATableProps) {
  const [sortBy, setSortBy] = useState<"pick_rate" | "wpa">("pick_rate");
  const [hovered, setHovered] = useState<HoveredState | null>(null);
  const itemMetaCache = useRef<Map<number, { name: string; icon_url: string }>>(
    new Map()
  );

  // Keep item metadata cached so chips retain icon & name across conditional updates
  for (const slot of slots) {
    for (const item of slot.items) {
      itemMetaCache.current.set(item.item_id, {
        name: item.name,
        icon_url: item.icon_url,
      });
    }
  }

  const orderedSlots = useMemo(() => {
    const byIndex = new Map<number, ItemSlotRow>();
    for (const s of slots) byIndex.set(s.slot_index, s);

    const ordered: ItemSlotRow[] = [];
    for (const idx of SLOT_ORDER) {
      const row = byIndex.get(idx);
      if (row && row.items.length > 0) ordered.push(row);
    }
    // Include any unexpected slot indices at the end
    for (const s of slots) {
      if (!SLOT_ORDER.includes(s.slot_index) && s.items.length > 0) {
        ordered.push(s);
      }
    }
    return ordered;
  }, [slots]);

  const selectedEntries = useMemo(() => {
    if (!selectedItems) return [];
    const entries = Object.entries(selectedItems).map(([slotStr, itemId]) => ({
      slotIndex: Number(slotStr),
      itemId,
      meta: itemMetaCache.current.get(itemId),
    }));
    entries.sort((a, b) => {
      const ia = SLOT_ORDER.indexOf(a.slotIndex);
      const ib = SLOT_ORDER.indexOf(b.slotIndex);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });
    return entries;
  }, [selectedItems, slots]);

  const isInteractive = Boolean(onToggleItem);

  const handleMouseEnter = (
    e: React.MouseEvent<HTMLElement>,
    item: ItemWPA,
    slotLabel: string
  ) => {
    const rect = e.currentTarget.getBoundingClientRect();
    setHovered({
      item,
      slotLabel,
      x: rect.left + rect.width / 2,
      y: rect.top,
    });
  };

  const handleMouseLeave = () => {
    setHovered(null);
  };

  const tooltipStyle = useMemo(() => {
    if (!hovered) return undefined;
    const width = 236;
    const pad = 12;
    const vw = typeof window !== "undefined" ? window.innerWidth : 1280;
    const left = Math.min(Math.max(hovered.x - width / 2, pad), vw - width - pad);
    const placeBelow = hovered.y < 156;
    return {
      left: `${left}px`,
      top: placeBelow ? `${hovered.y + 128}px` : `${hovered.y - 10}px`,
      transform: placeBelow ? "none" : "translateY(-100%)",
      width: `${width}px`,
    };
  }, [hovered]);

  return (
    <section className="space-y-3">
      {/* Header / Controls */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-[15px] font-semibold tracking-tight text-zinc-100">
            {title}
          </h2>
          {subtitle && (
            <p className="mt-0.5 text-xs text-zinc-500">{subtitle}</p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {showContextBar && (
            <div className="inline-flex items-center rounded-lg bg-[#0e1118] p-0.5 text-xs ring-1 ring-white/[0.08]">
              {CONTEXT_OPTIONS.map((opt) => {
                const active = context === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => onContextChange?.(opt.value)}
                    className={`rounded-md px-2.5 py-1 transition-all cursor-pointer ${
                      active
                        ? "bg-indigo-500/20 font-medium text-indigo-300 ring-1 ring-indigo-400/30"
                        : "text-zinc-400 hover:text-zinc-100"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
          )}

          {/* Sort Toggle */}
          <div className="inline-flex items-center rounded-lg bg-[#0e1118] p-0.5 text-xs ring-1 ring-white/[0.08]">
            <span className="px-2 text-[11px] text-zinc-500">Sort</span>
            <button
              type="button"
              onClick={() => setSortBy("pick_rate")}
              className={`rounded-md px-2.5 py-1 transition-all cursor-pointer ${
                sortBy === "pick_rate"
                  ? "bg-white/[0.12] font-medium text-white"
                  : "text-zinc-400 hover:text-zinc-100"
              }`}
            >
              Pick Rate
            </button>
            <button
              type="button"
              onClick={() => setSortBy("wpa")}
              className={`rounded-md px-2.5 py-1 transition-all cursor-pointer ${
                sortBy === "wpa"
                  ? "bg-emerald-500/18 font-medium text-emerald-300"
                  : "text-zinc-400 hover:text-zinc-100"
              }`}
            >
              WPA
            </button>
          </div>
        </div>
      </div>

      {/* Conditioned-on chip bar */}
      {selectedEntries.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-emerald-500/20 bg-emerald-500/[0.05] px-3 py-2 text-xs">
          <span className="font-medium text-emerald-300/90">Conditioned on:</span>
          <div className="flex flex-wrap items-center gap-1.5">
            {selectedEntries.map(({ slotIndex, itemId, meta }) => (
              <span
                key={`${slotIndex}-${itemId}`}
                className="inline-flex items-center gap-1.5 rounded-md border border-emerald-400/25 bg-[#0e1118] py-0.5 pl-1 pr-1.5 text-[11.5px] text-zinc-100"
              >
                {meta?.icon_url ? (
                  <img
                    src={meta.icon_url}
                    alt={meta.name}
                    className="h-4 w-4 rounded-[3px] object-cover ring-1 ring-white/10"
                  />
                ) : (
                  <span className="flex h-4 w-4 items-center justify-center rounded-[3px] bg-white/[0.06] text-[8px] font-medium text-zinc-400">
                    {(meta?.name ?? "#").slice(0, 1)}
                  </span>
                )}
                <span className="max-w-[120px] truncate font-medium">
                  {meta?.name ?? `Item ${itemId}`}
                </span>
                {onToggleItem && (
                  <button
                    type="button"
                    aria-label={`Remove ${meta?.name ?? `item ${itemId}`}`}
                    onClick={() => onToggleItem(slotIndex, itemId)}
                    className="ml-0.5 rounded p-0.5 text-zinc-400 transition-colors hover:bg-white/[0.08] hover:text-white cursor-pointer"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </span>
            ))}
          </div>
          <div className="ml-auto flex items-center gap-3">
            {conditionedMatches !== null && conditionedMatches !== undefined && (
              <span className="font-mono tabular-nums text-[11.5px] text-emerald-300/90">
                {conditionedMatches.toLocaleString()} games
              </span>
            )}
            {onClearSelected && (
              <button
                type="button"
                onClick={onClearSelected}
                className="rounded-md px-2 py-0.5 text-[11px] font-medium text-zinc-400 ring-1 ring-white/[0.08] transition-colors hover:bg-white/[0.06] hover:text-white cursor-pointer"
              >
                Clear all
              </button>
            )}
          </div>
        </div>
      )}

      {/* Horizontal Slot Strips */}
      <div className="relative">
        {loading && (
          <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded-lg bg-[#07090e]/35 backdrop-blur-[1px] transition-opacity">
            <div className="flex items-center gap-2 rounded-full border border-white/[0.1] bg-[#141824]/95 px-3 py-1.5 text-xs text-zinc-200 shadow-lg">
              <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-400" />
              <span>Updating matrix…</span>
            </div>
          </div>
        )}

        <div
          className={`transition-opacity ${
            loading ? "opacity-60 pointer-events-none" : "opacity-100"
          }`}
        >
          {orderedSlots.length === 0 ? (
            <div className="surface-card px-6 py-10 text-center text-xs text-zinc-500">
              No item data available for this filter selection.
            </div>
          ) : (
            <div className="space-y-1.5">
              {orderedSlots.map((slot) => {
                const sortedItems = [...slot.items].sort((a, b) =>
                  sortBy === "wpa" ? b.wpa - a.wpa : b.pick_rate - a.pick_rate
                );

                return (
                  <div
                    key={slot.slot_index}
                    className="flex overflow-hidden rounded-lg border border-white/[0.07] bg-[#0b0e15]"
                  >
                    {/* Sticky left label column */}
                    <div className="flex w-[76px] shrink-0 select-none flex-col items-center justify-center border-r border-white/[0.07] bg-[#0e121b] py-2">
                      <div className="flex h-[48px] flex-col items-center justify-center">
                        {renderSlotTitle(slot.slot_index, slot.slot_label)}
                      </div>
                      <div className="flex h-[19px] items-center justify-center text-[10.5px] font-semibold text-emerald-400">
                        WPA
                      </div>
                      <div className="flex h-[18px] items-center justify-center text-[10.5px] font-medium text-zinc-300">
                        Pick Rate
                      </div>
                      <div className="flex h-[16px] items-center justify-center text-[10px] text-zinc-500">
                        Games
                      </div>
                    </div>

                    {/* Tight horizontal scrollable item strip matching Lolalytics density */}
                    <div className="lol-scroll flex flex-1 gap-0.5 overflow-x-auto px-1.5 py-2">
                      {sortedItems.map((item) => {
                        const isSelected =
                          selectedItems?.[slot.slot_index] === item.item_id;
                        const cellClassName = `flex w-[54px] shrink-0 flex-col items-center rounded-md py-0.5 transition-all ${
                          isInteractive ? "cursor-pointer" : "cursor-default"
                        } ${
                          isSelected
                            ? "scale-[1.03] bg-emerald-500/15 ring-2 ring-emerald-400 shadow-[0_0_12px_rgba(52,211,153,0.2)]"
                            : "hover:bg-white/[0.05]"
                        }`;

                        const innerContent = (
                          <>
                            <div className="relative flex h-[48px] items-center justify-center">
                              {item.icon_url ? (
                                <img
                                  src={item.icon_url}
                                  alt={item.name}
                                  className="h-10 w-10 rounded-[5px] object-cover ring-1 ring-white/15"
                                  loading="lazy"
                                />
                              ) : (
                                <div className="flex h-10 w-10 items-center justify-center rounded-[5px] bg-white/[0.05] text-[10px] font-medium text-zinc-500 ring-1 ring-white/10">
                                  {item.name.slice(0, 2)}
                                </div>
                              )}
                              {isSelected && (
                                <span className="absolute -right-0.5 top-0.5 flex h-3.5 w-3.5 items-center justify-center rounded-full bg-emerald-400 text-[#07090e] shadow-sm ring-1 ring-[#0b0e15]">
                                  <Check className="h-2.5 w-2.5 stroke-[3]" />
                                </span>
                              )}
                            </div>
                            <div
                              className={`flex h-[19px] items-center justify-center font-mono text-[11.5px] font-semibold ${wpaColorClass(
                                item.wpa
                              )}`}
                            >
                              {formatWPA(item.wpa)}
                            </div>
                            <div className="flex h-[18px] items-center justify-center font-mono text-[11px] text-zinc-200">
                              {item.pick_rate.toFixed(1)}
                            </div>
                            <div className="flex h-[16px] items-center justify-center font-mono text-[10px] text-zinc-500">
                              {item.games.toLocaleString()}
                            </div>
                          </>
                        );

                        return isInteractive ? (
                          <button
                            key={item.item_id}
                            type="button"
                            aria-pressed={isSelected}
                            onClick={() => onToggleItem?.(slot.slot_index, item.item_id)}
                            onMouseEnter={(e) =>
                              handleMouseEnter(e, item, slot.slot_label)
                            }
                            onMouseLeave={handleMouseLeave}
                            className={cellClassName}
                          >
                            {innerContent}
                          </button>
                        ) : (
                          <div
                            key={item.item_id}
                            onMouseEnter={(e) =>
                              handleMouseEnter(e, item, slot.slot_label)
                            }
                            onMouseLeave={handleMouseLeave}
                            className={cellClassName}
                          >
                            {innerContent}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Fixed-position floating tooltip (never clipped by overflow-x-auto) */}
      {hovered && tooltipStyle && (
        <div
          style={tooltipStyle}
          className="pointer-events-none fixed z-50 rounded-xl border border-white/[0.12] bg-[#141824]/98 p-3 shadow-2xl shadow-black/70 backdrop-blur-xl"
        >
          <div className="mb-2 flex items-center gap-2.5 border-b border-white/[0.07] pb-2">
            {hovered.item.icon_url ? (
              <img
                src={hovered.item.icon_url}
                alt={hovered.item.name}
                className="h-8 w-8 shrink-0 rounded-[5px] object-cover ring-1 ring-white/15"
              />
            ) : (
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[5px] bg-white/[0.06] text-[10px] font-semibold text-zinc-400">
                {hovered.item.name.slice(0, 2)}
              </div>
            )}
            <div className="min-w-0">
              <div className="truncate text-xs font-semibold text-white">
                {hovered.item.name}
              </div>
              <div className="text-[10.5px] text-zinc-400">
                {hovered.slotLabel}
              </div>
            </div>
          </div>

          <div className="space-y-1.5 text-[11.5px]">
            <div className="flex items-center justify-between gap-3">
              <span className="text-zinc-400">ΔW (WPA)</span>
              <span
                className={`font-mono font-semibold ${wpaColorClass(
                  hovered.item.wpa
                )}`}
              >
                {formatWPA(hovered.item.wpa)}
                <span className="ml-1 text-[10.5px] font-normal text-zinc-500">
                  ± {hovered.item.ci95.toFixed(2)}
                </span>
              </span>
            </div>

            {hovered.item.initial_wp !== undefined && (
              <div className="flex items-center justify-between gap-3">
                <span className="text-zinc-400">Initial WP (W)</span>
                <span className="font-mono text-zinc-200">
                  {hovered.item.initial_wp.toFixed(2)}%
                </span>
              </div>
            )}

            <div className="flex items-center justify-between gap-3">
              <span className="text-zinc-400">Raw WR</span>
              <span className="font-mono text-zinc-200">
                {hovered.item.win_rate.toFixed(2)}%
              </span>
            </div>

            <div className="flex items-center justify-between gap-3">
              <span className="text-zinc-400">Pick Rate</span>
              <span className="font-mono text-zinc-200">
                {hovered.item.pick_rate.toFixed(2)}%
              </span>
            </div>

            <div className="flex items-center justify-between gap-3">
              <span className="text-zinc-400">Games</span>
              <span className="font-mono text-zinc-300">
                {hovered.item.games.toLocaleString()}
              </span>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
