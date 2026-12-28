"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpDown, Search } from "lucide-react";
import { FilterBar } from "@/components/FilterBar";
import { Sparkline } from "@/components/Sparkline";
import { apiFetch, buildQuery, ChampionMetaRow } from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatRole, formatScalingLabel } from "@/lib/labels";

type SortKey =
  | "win_rate"
  | "pick_rate"
  | "blindability"
  | "true_spread_pct"
  | "centrality"
  | "mastery_delta"
  | "games";

function shapeBadge(shape: string): string {
  switch (shape) {
    case "Rising":
      return "text-emerald-300 bg-emerald-500/10 ring-emerald-500/20";
    case "Falling":
      return "text-rose-300 bg-rose-500/10 ring-rose-500/20";
    case "U-Shaped":
      return "text-sky-300 bg-sky-500/10 ring-sky-500/20";
    case "Inverted-U":
      return "text-amber-300 bg-amber-500/10 ring-amber-500/20";
    default:
      return "text-zinc-300 bg-white/[0.04] ring-white/[0.08]";
  }
}

export default function MetaPage() {
  const { filters } = useFilters();
  const [rows, setRows] = useState<ChampionMetaRow[]>([]);
  const [totalMatches, setTotalMatches] = useState(0);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [sortKey, setSortKey] = useState<SortKey>("win_rate");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  useEffect(() => {
    let active = true;
    setLoading(true);
    const q = buildQuery({
      start_date: filters.startDate,
      end_date: filters.endDate,
      tier: filters.tier,
      region: filters.region,
      role: filters.role,
    });
    apiFetch<{ champions: ChampionMetaRow[]; total_matches_sampled: number }>(`/api/v1/meta${q}`)
      .then((res) => {
        if (!active) return;
        setRows(res.champions);
        setTotalMatches(res.total_matches_sampled);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [filters]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = q
      ? rows.filter(
          (r) =>
            r.name.toLowerCase().includes(q) ||
            r.role.toLowerCase().includes(q)
        )
      : rows;
    return [...list].sort((a, b) =>
      sortDir === "desc" ? b[sortKey] - a[sortKey] : a[sortKey] - b[sortKey]
    );
  }, [rows, search, sortKey, sortDir]);

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else {
      setSortKey(key);
      setSortDir(key === "true_spread_pct" ? "asc" : "desc");
    }
  };

  const renderSortHeader = (label: string, key: SortKey, title?: string) => (
    <th
      title={title}
      onClick={() => toggleSort(key)}
      className="px-2.5 py-3.5 text-right text-[11px] font-medium uppercase tracking-wider text-zinc-500 cursor-pointer select-none hover:text-zinc-200 transition-colors whitespace-nowrap"
    >
      <span className="inline-flex items-center justify-end gap-1">
        {label}
        <ArrowUpDown
          className={`w-3 h-3 transition-colors ${
            sortKey === key ? "text-emerald-400" : "text-zinc-700"
          }`}
        />
      </span>
    </th>
  );

  return (
    <div className="min-h-screen bg-[#07090e]">
      <FilterBar />
      <main className="max-w-[1380px] mx-auto px-5 sm:px-8 py-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">Champions</h1>
            <p className="text-[13px] text-zinc-400 mt-1">
              <span className="font-mono tabular-nums text-zinc-300">
                {totalMatches.toLocaleString()}
              </span>{" "}
              ranked matches · Odds-ratio normalized deltas &amp; noise-corrected blindability
            </p>
          </div>

          <div className="relative w-full sm:w-80">
            <Search className="w-4 h-4 text-zinc-500 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter champion or role…"
              className="w-full rounded-xl bg-[#0e1118] border border-white/[0.07] pl-10 pr-4 py-2 text-[13px] text-zinc-100 placeholder-zinc-500 outline-none focus:border-emerald-400/50 focus:ring-2 focus:ring-emerald-400/10 transition-all"
            />
          </div>
        </div>

        <div className="surface-card overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="border-b border-white/[0.07] bg-white/[0.015]">
              <tr>
                <th className="px-5 py-3.5 text-left text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Champion
                </th>
                <th className="px-3 py-3.5 text-left text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Role
                </th>
                {renderSortHeader("Win Rate", "win_rate")}
                {renderSortHeader("Pick %", "pick_rate")}
                {renderSortHeader(
                  "Blindable",
                  "blindability",
                  "100 − 5-role probability of facing ≥1 counter (2%+ below odds-ratio expected WR)"
                )}
                <th
                  title="Binomial noise-corrected matchup spread (lower = more consistent)"
                  onClick={() => toggleSort("true_spread_pct")}
                  className="px-2.5 py-3.5 text-right text-[11px] font-medium uppercase tracking-wider text-zinc-500 cursor-pointer select-none hover:text-zinc-200 transition-colors whitespace-nowrap"
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    True <span className="normal-case">σ</span>
                    <ArrowUpDown
                      className={`w-3 h-3 transition-colors ${
                        sortKey === "true_spread_pct" ? "text-emerald-400" : "text-zinc-700"
                      }`}
                    />
                  </span>
                </th>
                <th className="px-3 py-3.5 text-left text-[11px] font-medium uppercase tracking-wider text-zinc-500 whitespace-nowrap">
                  Scaling Curve
                </th>
                {renderSortHeader(
                  "Draft Flex",
                  "centrality",
                  "Eigenvector Centrality (0–100): measures how well this champion fits across diverse high-synergy team comps"
                )}
                {renderSortHeader("Mastery Δ", "mastery_delta")}
                {renderSortHeader("Games", "games")}
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.04]">
              {loading ? (
                <tr>
                  <td colSpan={10} className="py-20 text-center text-zinc-500 text-sm">
                    Computing regularized meta metrics…
                  </td>
                </tr>
              ) : filtered.length === 0 ? (
                <tr>
                  <td colSpan={10} className="py-20 text-center text-zinc-500 text-sm">
                    No champions match your filters.
                  </td>
                </tr>
              ) : (
                filtered.map((c) => (
                  <tr
                    key={c.champion_id}
                    className="group hover:bg-white/[0.025] transition-colors"
                  >
                    <td className="px-4 py-3">
                      <Link
                        href={`/champions/${c.champion_id}`}
                        className="flex items-center gap-3 min-w-[165px]"
                      >
                        {c.icon_url ? (
                          <img
                            src={c.icon_url}
                            alt={c.name}
                            className="w-9 h-9 rounded-lg ring-1 ring-white/10 bg-[#141824] object-cover shrink-0"
                          />
                        ) : (
                          <div className="w-9 h-9 rounded-lg ring-1 ring-white/10 bg-[#141824] flex items-center justify-center text-xs font-semibold text-zinc-400 shrink-0">
                            {c.name.slice(0, 2)}
                          </div>
                        )}
                        <div className="min-w-0 font-medium text-zinc-100 group-hover:text-emerald-300 transition-colors truncate">
                          {c.name}
                        </div>
                      </Link>
                    </td>
                    <td className="px-2 py-3">
                      <span className="inline-block px-2 py-0.5 rounded-md text-[11px] font-medium bg-white/[0.04] text-zinc-300 ring-1 ring-white/[0.07]">
                        {formatRole(c.role)}
                      </span>
                    </td>
                    <td
                      className={`px-2.5 py-3 text-right font-mono tabular-nums font-semibold ${
                        c.win_rate >= 51.5
                          ? "text-emerald-400"
                          : c.win_rate <= 48.5
                          ? "text-rose-400"
                          : "text-zinc-200"
                      }`}
                    >
                      {c.win_rate.toFixed(2)}%
                    </td>
                    <td className="px-2.5 py-3 text-right font-mono tabular-nums text-zinc-400">
                      {c.pick_rate.toFixed(1)}%
                    </td>
                    <td className="px-2.5 py-3 text-right">
                      <div className="flex flex-col items-end gap-0.5">
                        <span
                          className={`font-mono tabular-nums font-semibold leading-none ${
                            c.blindability >= 60
                              ? "text-emerald-400"
                              : c.blindability <= 30
                              ? "text-rose-400"
                              : "text-zinc-200"
                          }`}
                        >
                          {c.blindability.toFixed(0)}
                        </span>
                        <span className="font-mono tabular-nums text-[10px] text-zinc-500 leading-none">
                          {c.counter_risk_pct.toFixed(0)}% risk
                        </span>
                      </div>
                    </td>
                    <td className="px-2.5 py-3 text-right font-mono tabular-nums text-zinc-400">
                      {c.true_spread_pct.toFixed(2)}%
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex items-center gap-2.5">
                        <Sparkline values={c.scaling_sparkline} shape={c.scaling_archetype} />
                        <span
                          className={`px-2 py-0.5 rounded-md text-[10px] font-medium ring-1 whitespace-nowrap ${shapeBadge(
                            c.scaling_archetype
                          )}`}
                        >
                          {formatScalingLabel(c.scaling_archetype)}
                        </span>
                      </div>
                    </td>
                    <td className="px-2.5 py-3 text-right font-mono tabular-nums text-zinc-300">
                      {c.centrality.toFixed(0)}
                    </td>
                    <td className="px-2.5 py-3 text-right font-mono tabular-nums">
                      <span
                        className={
                          c.mastery_delta >= 3 ? "text-indigo-300 font-medium" : "text-zinc-400"
                        }
                      >
                        {c.mastery_delta >= 0 ? "+" : ""}
                        {c.mastery_delta.toFixed(1)}%
                      </span>
                    </td>
                    <td className="px-3 py-3 text-right font-mono tabular-nums text-zinc-500 text-xs">
                      {c.games.toLocaleString()}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </main>
    </div>
  );
}
