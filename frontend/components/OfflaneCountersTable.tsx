"use client";

import { useState } from "react";
import Link from "next/link";
import { RoleIcon } from "@/components/RoleIcon";
import { cancelPrefetch, OfflaneRoleCounters, PairRow, schedulePrefetch } from "@/lib/api";
import { formatRole } from "@/lib/labels";

type OfflaneSort = "worst" | "best" | "games";

const SORT_OPTIONS: { id: OfflaneSort; label: string }[] = [
  { id: "worst", label: "Counters" },
  { id: "best", label: "Favorable" },
  { id: "games", label: "Most Played" },
];

function sortMatchups(matchups: readonly PairRow[], mode: OfflaneSort): PairRow[] {
  const copy = [...matchups];
  if (mode === "worst") return copy.sort((a, b) => a.delta - b.delta);
  if (mode === "best") return copy.sort((a, b) => b.delta - a.delta);
  return copy.sort((a, b) => b.games - a.games);
}

function deltaCls(v: number): string {
  if (v >= 0.4) return "text-emerald-400";
  if (v > 0) return "text-emerald-300/90";
  if (v <= -0.4) return "text-rose-400";
  if (v < 0) return "text-rose-300/90";
  return "text-zinc-400";
}

function wrCls(wr: number): string {
  if (wr >= 51.5) return "text-emerald-400";
  if (wr <= 48.5) return "text-rose-400";
  return "text-zinc-200";
}

function OfflaneStrip({
  champId,
  myRole,
  row,
  sortMode,
}: {
  champId: number;
  myRole: string;
  row: OfflaneRoleCounters;
  sortMode: OfflaneSort;
}) {
  const sorted = sortMatchups(row.matchups, sortMode).slice(0, 12);
  if (sorted.length === 0) return null;
  const roleLabel = formatRole(row.role);
  return (
    <div className="flex border-b border-white/[0.06] last:border-b-0">
      <div className="sticky left-0 z-10 flex w-[92px] shrink-0 flex-col justify-between border-r border-white/[0.07] bg-[#0b0e15] px-2.5 py-2.5 text-right">
        <div className="flex h-[52px] flex-col items-center justify-center gap-1">
          <RoleIcon role={row.role} size={22} />
          <span className="text-[10px] font-semibold uppercase tracking-wider text-zinc-400">
            {roleLabel}
          </span>
        </div>
        <div className="mt-1.5 flex flex-col gap-1 text-[10.5px] leading-tight">
          <span className="font-medium text-amber-300/90">Delta</span>
          <span className="font-medium text-emerald-400/90">Win Rate</span>
          <span className="text-zinc-500">Exp WR</span>
          <span className="text-zinc-400">Games</span>
        </div>
      </div>

      <div className="flex flex-1 gap-1 overflow-x-auto px-2 py-2.5">
        {sorted.map((m) => (
          <Link
            key={m.champion_id}
            href={`/matchups/${champId}/${m.champion_id}?roleA=${encodeURIComponent(myRole)}&roleB=${encodeURIComponent(row.role)}`}
            onMouseEnter={() =>
              schedulePrefetch(
                `/api/v1/matchups/${champId}/${m.champion_id}?role_a=${encodeURIComponent(myRole)}&role_b=${encodeURIComponent(row.role)}`,
                100
              )
            }
            onMouseLeave={cancelPrefetch}
            onTouchStart={() =>
              schedulePrefetch(
                `/api/v1/matchups/${champId}/${m.champion_id}?role_a=${encodeURIComponent(myRole)}&role_b=${encodeURIComponent(row.role)}`,
                0
              )
            }
            title={`${m.name} (${roleLabel}) · Raw ${m.raw_delta >= 0 ? "+" : ""}${m.raw_delta.toFixed(2)}%`}
            className="flex w-[68px] shrink-0 flex-col items-center rounded-lg px-1 py-1 hover:bg-white/[0.05] transition-colors group"
          >
            <div className="flex h-[52px] flex-col items-center justify-center gap-0.5">
              {m.icon_url ? (
                <img
                  src={m.icon_url}
                  alt={m.name}
                  width={40}
                  height={40}
                  loading="lazy"
                  decoding="async"
                  className="h-10 w-10 rounded-lg ring-1 ring-white/10 object-cover bg-[#141824] group-hover:ring-emerald-400/50 transition-all"
                />
              ) : (
                <div className="flex h-10 w-10 items-center justify-center rounded-lg ring-1 ring-white/10 bg-[#141824] text-[10px] font-semibold text-zinc-400">
                  {m.name.slice(0, 2)}
                </div>
              )}
              <span className="w-full truncate text-center text-[9.5px] text-zinc-400 group-hover:text-zinc-100">
                {m.name}
              </span>
            </div>
            <div className="mt-1.5 flex w-full flex-col items-center gap-1 font-mono tabular-nums text-[11px] leading-tight">
              <span className={`font-semibold ${deltaCls(m.delta)}`}>
                {m.delta >= 0 ? "+" : ""}
                {m.delta.toFixed(2)}
              </span>
              <span className={`font-medium ${wrCls(m.win_rate)}`}>
                {m.win_rate.toFixed(1)}%
              </span>
              <span className="text-[10.5px] text-zinc-500">
                {m.expected_wr !== undefined ? `${m.expected_wr.toFixed(1)}%` : "—"}
              </span>
              <span className="text-[10px] text-zinc-400">
                {m.games.toLocaleString()}
              </span>
            </div>
          </Link>
        ))}
      </div>
    </div>
  );
}

export function OfflaneCountersTable({
  champId,
  myRole,
  rows,
}: {
  champId: number;
  myRole: string;
  rows: OfflaneRoleCounters[];
}) {
  const [sortMode, setSortMode] = useState<OfflaneSort>("worst");
  if (rows.length === 0) return null;

  return (
    <section className="surface-card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-4">
        <div>
          <h2 className="text-[15px] font-semibold text-white">Off-Lane Counters</h2>
          <p className="mt-0.5 text-xs text-zinc-500">
            Matchups outside your lane
          </p>
        </div>
        <div className="inline-flex rounded-lg bg-[#07090e] p-0.5 text-xs ring-1 ring-white/[0.08]">
          {SORT_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setSortMode(opt.id)}
              className={`rounded-md px-2.5 py-1 transition-all cursor-pointer ${
                sortMode === opt.id
                  ? "bg-[#141824] text-white"
                  : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>
      </div>

      <div>
        {rows.map((row) => (
          <OfflaneStrip
            key={row.role}
            champId={champId}
            myRole={myRole}
            row={row}
            sortMode={sortMode}
          />
        ))}
      </div>
    </section>
  );
}
