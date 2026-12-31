export interface PatchWindow {
  id: string;
  start: string;
  end: string;
}

export interface UpcomingPatch {
  id: string;
  start: string;
}

const PATCH_SCHEDULE: readonly UpcomingPatch[] = [
  { id: "26.24", start: "2026-12-09" },
  { id: "27.01", start: "2027-01-06" },
  { id: "27.02", start: "2027-01-26" },
  { id: "27.03", start: "2027-02-09" },
  { id: "27.04", start: "2027-02-23" },
  { id: "27.05", start: "2027-03-09" },
  { id: "27.06", start: "2027-03-23" },
  { id: "27.07", start: "2027-04-06" },
  { id: "27.08", start: "2027-04-20" },
  { id: "27.09", start: "2027-05-04" },
  { id: "27.10", start: "2027-05-18" },
  { id: "27.11", start: "2027-06-01" },
  { id: "27.12", start: "2027-06-15" },
  { id: "27.13", start: "2027-06-29" },
  { id: "27.14", start: "2027-07-20" },
  { id: "27.15", start: "2027-08-03" },
  { id: "27.16", start: "2027-08-17" },
  { id: "27.17", start: "2027-08-31" },
  { id: "27.18", start: "2027-09-14" },
  { id: "27.19", start: "2027-09-28" },
  { id: "27.20", start: "2027-10-12" },
  { id: "27.21", start: "2027-10-26" },
  { id: "27.22", start: "2027-11-09" },
  { id: "27.23", start: "2027-11-22" },
  { id: "27.24", start: "2027-12-07" },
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

function subtractOneDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() - 1);
  return dt.toISOString().slice(0, 10);
}

function clampStart(start: string, minDate?: string): string {
  return minDate && start < minDate ? minDate : start;
}

export function formatShortPatchDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return iso;
  return `${MONTHS_SHORT[m - 1] ?? ""} ${d}`;
}

export function getUnlockedPatches(
  todayIso: string,
  maxDate?: string
): { unlocked: PatchWindow[]; nextUpcoming: UpcomingPatch | null } {
  const cutoff = maxDate && maxDate > todayIso ? maxDate : todayIso;
  const active = PATCH_SCHEDULE.filter((p) => p.start <= cutoff);
  const nextUpcoming = PATCH_SCHEDULE.find((p) => p.start > cutoff) ?? null;

  const chronological: PatchWindow[] = [];
  for (let i = 0; i < active.length; i += 1) {
    const cur = active[i];
    if (!cur) continue;
    const next = active[i + 1];
    const end = next ? subtractOneDay(next.start) : cutoff;
    chronological.push({ id: cur.id, start: cur.start, end });
  }
  return { unlocked: chronological.reverse(), nextUpcoming };
}

export function matchSelectedPatches(
  startDate: string,
  endDate: string,
  unlocked: readonly PatchWindow[],
  minDate?: string
): string[] {
  if (!startDate || !endDate || unlocked.length === 0) return [];
  const chrono = [...unlocked].reverse();
  const startIdx = chrono.findIndex((p) => clampStart(p.start, minDate) === startDate);
  if (startIdx === -1) return [];
  const endIdx = chrono.findIndex((p, i) => i >= startIdx && p.end === endDate);
  if (endIdx === -1) return [];
  return chrono.slice(startIdx, endIdx + 1).map((p) => p.id);
}

function computeNextRange(
  clickedIdx: number,
  selectedIndices: readonly number[]
): [number, number] {
  const first = selectedIndices[0];
  const last = selectedIndices[selectedIndices.length - 1];
  if (first === undefined || last === undefined) return [clickedIdx, clickedIdx];
  if (!selectedIndices.includes(clickedIdx)) {
    return [Math.min(first, clickedIdx), Math.max(last, clickedIdx)];
  }
  if (selectedIndices.length === 1) return [clickedIdx, clickedIdx];
  if (clickedIdx === first) return [first + 1, last];
  if (clickedIdx === last) return [first, last - 1];
  return [clickedIdx, clickedIdx];
}

export function togglePatchSelection(
  clickedId: string,
  currentSelected: readonly string[],
  unlocked: readonly PatchWindow[],
  minDate?: string
): { start: string; end: string } {
  const chrono = [...unlocked].reverse();
  const clickedIdx = chrono.findIndex((p) => p.id === clickedId);
  if (clickedIdx === -1) {
    const fallback = unlocked[0];
    return fallback ? { start: clampStart(fallback.start, minDate), end: fallback.end } : { start: "", end: "" };
  }
  const selectedIndices = chrono
    .map((p, idx) => (currentSelected.includes(p.id) ? idx : -1))
    .filter((idx) => idx >= 0);

  const [lo, hi] = computeNextRange(clickedIdx, selectedIndices);
  const startPatch = chrono[lo];
  const endPatch = chrono[hi];
  if (!startPatch || !endPatch) return { start: "", end: "" };
  return { start: clampStart(startPatch.start, minDate), end: endPatch.end };
}

export function formatPatchSelectionLabel(selectedIds: readonly string[]): string | null {
  if (selectedIds.length === 0) return null;
  const first = selectedIds[0];
  if (selectedIds.length === 1 && first) return `Patch ${first}`;
  const last = selectedIds[selectedIds.length - 1];
  return first && last ? `Patches ${first}–${last}` : null;
}
