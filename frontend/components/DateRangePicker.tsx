"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Calendar, Check, ChevronLeft, ChevronRight, Lock } from "lucide-react";
import {
  formatPatchSelectionLabel,
  formatShortPatchDate,
  getUnlockedPatches,
  matchSelectedPatches,
  PatchWindow,
  togglePatchSelection,
  UpcomingPatch,
} from "@/lib/patches";

export interface DateRangePickerProps {
  startDate: string;
  endDate: string;
  minDate?: string;
  maxDate?: string;
  onChange: (start: string, end: string) => void;
}

const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];
const MONTHS_SHORT = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
];

function parseISO(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return new Date();
  return new Date(Date.UTC(y, m - 1, d));
}

function toISO(d: Date): string {
  const y = d.getUTCFullYear();
  const m = String(d.getUTCMonth() + 1).padStart(2, "0");
  const day = String(d.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

function diffDays(startIso: string, endIso: string): number {
  const a = parseISO(startIso);
  const b = parseISO(endIso);
  const ms = Math.abs(b.getTime() - a.getTime());
  return Math.round(ms / 86_400_000);
}

function formatRangeLabel(startIso: string, endIso: string): string {
  if (!startIso || !endIso) return "All Dates";
  const s = parseISO(startIso);
  const e = parseISO(endIso);
  const sStr = `${MONTHS_SHORT[s.getUTCMonth()]} ${s.getUTCDate()}`;
  const eStr = `${MONTHS_SHORT[e.getUTCMonth()]} ${e.getUTCDate()}`;
  if (startIso === endIso) {
    return `${sStr}, ${e.getUTCFullYear()} · 1d`;
  }
  const days = diffDays(startIso, endIso);
  if (s.getUTCFullYear() === e.getUTCFullYear()) {
    return `${sStr} – ${eStr}, ${e.getUTCFullYear()} · ${days}d`;
  }
  return `${sStr}, ${s.getUTCFullYear()} – ${eStr}, ${e.getUTCFullYear()} · ${days}d`;
}

function buildMonthGrid(year: number, month: number): (Date | null)[] {
  const firstDay = new Date(Date.UTC(year, month, 1)).getUTCDay();
  const daysInMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const cells: (Date | null)[] = [];
  for (let i = 0; i < firstDay; i++) cells.push(null);
  for (let d = 1; d <= daysInMonth; d++) cells.push(new Date(Date.UTC(year, month, d)));
  while (cells.length % 7 !== 0) cells.push(null);
  return cells;
}

const PRESETS: { id: string; label: string; days: number | null }[] = [
  { id: "14", label: "14d", days: 14 },
  { id: "30", label: "30d", days: 30 },
  { id: "60", label: "60d", days: 60 },
  { id: "90", label: "90d", days: 90 },
  { id: "all", label: "All", days: null },
];

function dayCellWrapClass(isStart: boolean, isEnd: boolean, inRange: boolean, single: boolean): string {
  if (inRange) return "bg-emerald-500/12";
  if (isStart && !single) return "rounded-l-md bg-gradient-to-r from-transparent to-emerald-500/12";
  if (isEnd && !single) return "rounded-r-md bg-gradient-to-l from-transparent to-emerald-500/12";
  return "";
}

function dayCellBtnClass(isDisabled: boolean, isEndpoint: boolean, inRange: boolean): string {
  if (isDisabled) return "text-zinc-700 cursor-not-allowed";
  if (isEndpoint) return "bg-emerald-500 font-semibold text-zinc-950 shadow-sm shadow-emerald-500/30 cursor-pointer";
  if (inRange) return "text-emerald-200 hover:bg-emerald-500/25 cursor-pointer";
  return "text-zinc-300 hover:bg-white/[0.08] hover:text-white cursor-pointer";
}

function PatchPresetSidebar({
  unlocked,
  nextUpcoming,
  selectedPatches,
  startDate,
  minDate,
  currentDays,
  onTogglePatch,
  onSelectPreset,
}: {
  unlocked: readonly PatchWindow[];
  nextUpcoming: UpcomingPatch | null;
  selectedPatches: readonly string[];
  startDate: string;
  minDate?: string;
  currentDays: number;
  onTogglePatch: (id: string) => void;
  onSelectPreset: (days: number | null) => void;
}) {
  const allKey = minDate ?? "";
  const isAll = !startDate || startDate === allKey;
  return (
    <div className="flex w-full sm:w-[124px] flex-col border-b sm:border-b-0 sm:border-r border-white/[0.07] bg-[#0b0e15] p-2">
      <span className="px-2 pb-1 pt-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
        Patches
      </span>
      <div className="flex max-h-[150px] flex-col gap-1 overflow-y-auto pr-0.5">
        {nextUpcoming && (
          <button
            type="button"
            disabled
            title={`Unlocks ${formatShortPatchDate(nextUpcoming.start)}, ${nextUpcoming.start.slice(0, 4)}`}
            className="flex h-7 items-center justify-between rounded-md px-2 text-[11px] text-zinc-600 cursor-not-allowed"
          >
            <span className="inline-flex items-center gap-1 font-mono">
              <Lock className="h-2.5 w-2.5" />
              {nextUpcoming.id}
            </span>
            <span className="text-[10px]">{formatShortPatchDate(nextUpcoming.start)}</span>
          </button>
        )}
        {unlocked.map((patch) => {
          const active = selectedPatches.includes(patch.id);
          return (
            <button
              key={patch.id}
              type="button"
              aria-pressed={active}
              onClick={() => onTogglePatch(patch.id)}
              className={`flex h-7 items-center justify-between rounded-md px-2 text-xs font-medium transition-colors cursor-pointer ${
                active
                  ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-400/30"
                  : "text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
              }`}
            >
              <span className="font-mono">{patch.id}</span>
              {active && <Check className="h-3 w-3 shrink-0" />}
            </button>
          );
        })}
      </div>

      <span className="mt-2 border-t border-white/[0.07] px-2 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
        Presets
      </span>
      <div className="flex flex-col gap-1">
        {PRESETS.map((p) => {
          const isActive =
            selectedPatches.length === 0 && (p.days === null ? isAll : !isAll && currentDays === p.days);
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => onSelectPreset(p.days)}
              className={`flex h-7 items-center justify-between rounded-md px-2 text-xs font-medium transition-colors cursor-pointer ${
                isActive
                  ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-400/30"
                  : "text-zinc-400 hover:bg-white/[0.06] hover:text-zinc-100"
              }`}
            >
              <span>{p.label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function DateRangePicker({
  startDate,
  endDate,
  minDate,
  maxDate,
  onChange,
}: DateRangePickerProps) {
  const [open, setOpen] = useState(false);
  const [viewDate, setViewDate] = useState<Date>(() => parseISO(endDate));
  const [pendingStart, setPendingStart] = useState<string | null>(null);
  const [hoveredDate, setHoveredDate] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
        setPendingStart(null);
        setHoveredDate(null);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        setPendingStart(null);
        setHoveredDate(null);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const handleToggle = () => {
    if (!open) {
      setViewDate(parseISO(endDate));
      setPendingStart(null);
      setHoveredDate(null);
    }
    setOpen((v) => !v);
  };

  const viewYear = viewDate.getUTCFullYear();
  const viewMonth = viewDate.getUTCMonth();
  const minD = useMemo(() => (minDate ? parseISO(minDate) : null), [minDate]);
  const canGoPrev =
    !minD ||
    viewYear > minD.getUTCFullYear() ||
    (viewYear === minD.getUTCFullYear() && viewMonth > minD.getUTCMonth());
  const cells = useMemo(() => buildMonthGrid(viewYear, viewMonth), [viewYear, viewMonth]);

  const previewStart = useMemo(() => {
    if (pendingStart && hoveredDate) {
      return pendingStart <= hoveredDate ? pendingStart : hoveredDate;
    }
    return pendingStart ?? startDate;
  }, [pendingStart, hoveredDate, startDate]);

  const previewEnd = useMemo(() => {
    if (pendingStart && hoveredDate) {
      return pendingStart <= hoveredDate ? hoveredDate : pendingStart;
    }
    return pendingStart ?? endDate;
  }, [pendingStart, hoveredDate, endDate]);

  const currentDays = useMemo(() => diffDays(startDate, endDate), [startDate, endDate]);
  const todayIso = toISO(new Date());
  const { unlocked: unlockedPatches, nextUpcoming } = useMemo(
    () => getUnlockedPatches(todayIso, maxDate),
    [todayIso, maxDate]
  );
  const selectedPatches = useMemo(
    () => matchSelectedPatches(startDate, endDate, unlockedPatches, minDate),
    [startDate, endDate, unlockedPatches, minDate]
  );
  const triggerLabel = useMemo(() => {
    const patchLabel = formatPatchSelectionLabel(selectedPatches);
    if (patchLabel && startDate && endDate) {
      return `${patchLabel} · ${diffDays(startDate, endDate)}d`;
    }
    return formatRangeLabel(startDate, endDate);
  }, [selectedPatches, startDate, endDate]);

  const handleTogglePatch = (patchId: string) => {
    const next = togglePatchSelection(patchId, selectedPatches, unlockedPatches, minDate);
    if (!next.start || !next.end) return;
    onChange(next.start, next.end);
    setViewDate(parseISO(next.end));
    setPendingStart(null);
    setHoveredDate(null);
  };

  const handleDayClick = (iso: string) => {
    if (minDate && iso < minDate) return;
    if (!pendingStart) {
      setPendingStart(iso);
      setHoveredDate(iso);
      return;
    }
    const s = pendingStart <= iso ? pendingStart : iso;
    const e = pendingStart <= iso ? iso : pendingStart;
    onChange(minDate && s < minDate ? minDate : s, e);
    setPendingStart(null);
    setHoveredDate(null);
    setOpen(false);
  };

  const handlePreset = (days: number | null) => {
    if (days === null) {
      onChange("", "");
      setViewDate(maxDate ? parseISO(maxDate) : new Date());
      setPendingStart(null);
      setHoveredDate(null);
      setOpen(false);
      return;
    }
    const todayIso = toISO(new Date());
    const end = maxDate && maxDate > todayIso ? parseISO(maxDate) : new Date();
    const start = new Date(end);
    start.setUTCDate(end.getUTCDate() - days);
    const raw = toISO(start);
    const sIso = minDate && raw < minDate ? minDate : raw;
    const eIso = toISO(end);
    onChange(sIso, eIso);
    setViewDate(end);
    setPendingStart(null);
    setHoveredDate(null);
    setOpen(false);
  };

  const shiftMonth = (delta: number) => {
    if (delta < 0 && !canGoPrev) return;
    setViewDate(new Date(Date.UTC(viewYear, viewMonth + delta, 1)));
  };

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        onClick={handleToggle}
        className={`inline-flex h-8 items-center gap-2 rounded-lg bg-[#0e1118] px-3 text-xs font-medium text-zinc-200 ring-1 transition-all cursor-pointer ${
          open
            ? "ring-indigo-400/50 bg-[#141824] text-white"
            : "ring-white/[0.08] hover:ring-white/[0.16] hover:bg-[#141824]"
        }`}
      >
        <Calendar className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
        <span className="font-mono tracking-tight whitespace-nowrap">
          {triggerLabel}
        </span>
      </button>

      {open && (
        <div className="absolute left-0 top-[calc(100%+8px)] z-50 flex flex-col sm:flex-row max-w-[calc(100vw-24px)] overflow-hidden rounded-xl border border-white/[0.12] bg-[#0d1017] shadow-2xl shadow-black/85">
          <PatchPresetSidebar
            unlocked={unlockedPatches}
            nextUpcoming={nextUpcoming}
            selectedPatches={selectedPatches}
            startDate={startDate}
            minDate={minDate}
            currentDays={currentDays}
            onTogglePatch={handleTogglePatch}
            onSelectPreset={handlePreset}
          />

          {/* Interactive Month Calendar */}
          <div className="w-[264px] p-3">
            <div className="mb-2.5 flex items-center justify-between">
              <button
                type="button"
                disabled={!canGoPrev}
                onClick={() => shiftMonth(-1)}
                className={`flex h-7 w-7 items-center justify-center rounded-md transition-colors ${
                  canGoPrev
                    ? "text-zinc-400 hover:bg-white/[0.07] hover:text-zinc-100 cursor-pointer"
                    : "text-zinc-700 cursor-not-allowed"
                }`}
                aria-label="Previous month"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="text-[13px] font-semibold text-zinc-100">
                {MONTHS[viewMonth]} {viewYear}
              </span>
              <button
                type="button"
                onClick={() => shiftMonth(1)}
                className="flex h-7 w-7 items-center justify-center rounded-md text-zinc-400 hover:bg-white/[0.07] hover:text-zinc-100 transition-colors cursor-pointer"
                aria-label="Next month"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            <div className="mb-1 grid grid-cols-7 text-center">
              {WEEKDAYS.map((wd) => (
                <span
                  key={wd}
                  className="py-1 text-[10px] font-medium uppercase tracking-wide text-zinc-500"
                >
                  {wd}
                </span>
              ))}
            </div>

            <div className="grid grid-cols-7 gap-y-0.5">
              {cells.map((date, idx) => {
                if (!date) {
                  return <div key={`empty-${idx}`} className="h-8" />;
                }
                const iso = toISO(date);
                const isDisabled = Boolean(minDate && iso < minDate);
                const isStart = !isDisabled && iso === previewStart;
                const isEnd = !isDisabled && iso === previewEnd;
                const isEndpoint = isStart || isEnd;
                const inRange = !isDisabled && iso > previewStart && iso < previewEnd;

                return (
                  <div
                    key={iso}
                    className={`flex h-8 items-center justify-center ${dayCellWrapClass(
                      isStart,
                      isEnd,
                      inRange,
                      previewStart === previewEnd
                    )}`}
                  >
                    <button
                      type="button"
                      disabled={isDisabled}
                      onClick={() => handleDayClick(iso)}
                      onMouseEnter={() => {
                        if (pendingStart && !isDisabled) setHoveredDate(iso);
                      }}
                      className={`flex h-7 w-7 items-center justify-center rounded-md font-mono text-[11.5px] transition-colors ${dayCellBtnClass(
                        isDisabled,
                        isEndpoint,
                        inRange
                      )}`}
                    >
                      {date.getUTCDate()}
                    </button>
                  </div>
                );
              })}
            </div>

            <div className="mt-2.5 flex items-center justify-between border-t border-white/[0.06] pt-2 text-[11px] text-zinc-500">
              <span>
                {pendingStart ? "Select end date…" : "Click start date"}
              </span>
              <span className="font-mono text-zinc-400">
                {pendingStart ?? `${currentDays}d`}
              </span>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
