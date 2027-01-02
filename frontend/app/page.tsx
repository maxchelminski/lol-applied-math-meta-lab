"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowUpDown, Loader2, Search } from "lucide-react";
import { FilterBar } from "@/components/FilterBar";
import { RoleIcon } from "@/components/RoleIcon";
import { MetaTableSkeletonRows } from "@/components/Skeletons";
import { Sparkline } from "@/components/Sparkline";
import {
  apiFetch,
  AsyncState,
  buildQuery,
  cancelPrefetch,
  ChampionMetaRow,
  readSessionCache,
  schedulePrefetch,
} from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatBlindPickTier, formatRole, formatScalingLabel, formatTeamFitTier } from "@/lib/labels";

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

function ThresholdInput({
  label,
  value,
  onChange,
  title,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  title: string;
}) {
  return (
    <label title={title} className="flex flex-col gap-1">
      <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-500 whitespace-nowrap">
        {label}
      </span>
      <input
        type="text"
        inputMode="decimal"
        value={value}
        onChange={(e) => onChange(e.target.value.replace(/[^0-9.]/g, ""))}
        className="w-16 rounded-lg bg-[#0e1118] border border-white/[0.07] px-2.5 py-1.5 text-center font-mono text-xs tabular-nums text-zinc-100 outline-none focus:border-emerald-400/50 focus:ring-2 focus:ring-emerald-400/10 transition-all"
      />
    </label>
  );
}

type MetaPayload = { champions: ChampionMetaRow[]; total_matches_sampled: number };

function MetaEmptyOrErrorRow({
  loading,
  loadError,
  hasRows,
  onRetry,
  onReset,
}: {
  loading: boolean;
  loadError: string | null;
  hasRows: boolean;
  onRetry: () => void;
  onReset: () => void;
}) {
  if (!hasRows && loading) {
    return <MetaTableSkeletonRows count={12} />;
  }
  if (loadError !== null && !hasRows) {
    return (
      <tr>
        <td colSpan={10} className="py-20 text-center text-sm">
          <div className="flex flex-col items-center gap-3">
            <span className="text-rose-300">Failed to load meta data: {loadError}</span>
            <button
              type="button"
              onClick={onRetry}
              className="rounded-lg bg-white/[0.06] px-3 py-1.5 text-xs font-medium text-zinc-200 ring-1 ring-white/[0.1] hover:bg-white/[0.1] transition-colors cursor-pointer"
            >
              Retry
            </button>
          </div>
        </td>
      </tr>
    );
  }
  return (
    <tr>
      <td colSpan={10} className="py-20 text-center text-zinc-500 text-sm">
        <div className="flex flex-col items-center gap-3">
          <span>No champions match your filters.</span>
          {hasRows && (
            <button
              type="button"
              onClick={onReset}
              className="rounded-lg bg-white/[0.06] px-3 py-1.5 text-xs font-medium text-zinc-200 ring-1 ring-white/[0.1] hover:bg-white/[0.1] transition-colors cursor-pointer"
            >
              Reset thresholds
            </button>
          )}
        </div>
      </td>
    </tr>
  );
}

export default function MetaPage() {
  const { filters } = useFilters();
  const q = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
    role: filters.role,
  });
  const [req, setReq] = useState<{ key: string; state: AsyncState<MetaPayload> }>({
    key: "",
    state: { status: "loading" },
  });
  const [retryTick, setRetryTick] = useState(0);
  const [search, setSearch] = useState("");
  const [minLanePct, setMinLanePct] = useState("2");
  const [minGames, setMinGames] = useState("100");
  const [minPickPct, setMinPickPct] = useState("0");
  const [sortKey, setSortKey] = useState<SortKey>("win_rate");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  useEffect(() => cancelPrefetch, []);

  useEffect(() => {
    let active = true;
    const path = `/api/v1/meta${q}`;
    const snap = readSessionCache<MetaPayload>(path);
    if (snap && retryTick === 0) {
      void Promise.resolve().then(() => {
        if (active) setReq({ key: q, state: { status: "ready", data: snap } });
      });
    }
    apiFetch<MetaPayload>(path)
      .then((data) => {
        if (active) setReq({ key: q, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active && (!snap || retryTick > 0)) {
          setReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed to load" } });
        }
      });
    return () => {
      active = false;
    };
  }, [q, retryTick]);

  const loading = req.key !== q || req.state.status === "loading";
  const loadError = req.key === q && req.state.status === "error" ? req.state.error : null;
  const rows = useMemo(() => (req.state.status === "ready" ? req.state.data.champions : []), [req.state]);
  const totalMatches = req.state.status === "ready" ? req.state.data.total_matches_sampled : 0;

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    const minLane = Number(minLanePct) || 0;
    const minG = Number(minGames) || 0;
    const minPick = Number(minPickPct) || 0;
    const list = rows.filter((r) => {
      if ((r.role_share ?? 100) < minLane || r.games < minG || r.pick_rate < minPick) return false;
      return !term || r.name.toLowerCase().includes(term) || r.role.toLowerCase().includes(term);
    });
    return [...list].sort((a, b) => {
      const av = a[sortKey] ?? (sortDir === "desc" ? -Infinity : Infinity);
      const bv = b[sortKey] ?? (sortDir === "desc" ? -Infinity : Infinity);
      return sortDir === "desc" ? bv - av : av - bv;
    });
  }, [rows, search, minLanePct, minGames, minPickPct, sortKey, sortDir]);

  const resetThresholds = () => {
    setMinLanePct("0");
    setMinGames("0");
    setMinPickPct("0");
  };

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
            <div className="flex items-center gap-2.5">
              <h1 className="text-2xl font-semibold tracking-tight text-white">Champions</h1>
              {loading && rows.length > 0 && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-2.5 py-0.5 text-[11px] font-medium text-zinc-300">
                  <Loader2 className="h-3 w-3 animate-spin text-emerald-400" />
                  Updating…
                </span>
              )}
            </div>
            <p className="text-[13px] text-zinc-400 mt-1">
              <span className="font-mono tabular-nums text-zinc-300">
                {totalMatches.toLocaleString()}
              </span>{" "}
              ranked matches
            </p>
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <div className="flex items-end gap-2">
              <ThresholdInput
                label="Min Lane %"
                value={minLanePct}
                onChange={setMinLanePct}
                title="Minimum % of a champion's games played in this lane"
              />
              <ThresholdInput
                label="Min Games"
                value={minGames}
                onChange={setMinGames}
                title="Minimum number of games in the selected filter"
              />
              <ThresholdInput
                label="Min Pick %"
                value={minPickPct}
                onChange={setMinPickPct}
                title="Minimum overall pick rate %"
              />
            </div>

            <div className="relative w-full sm:w-64">
              <Search className="w-4 h-4 text-zinc-500 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Filter champion or role…"
                className="w-full rounded-xl bg-[#0e1118] border border-white/[0.07] pl-10 pr-4 py-1.5 text-[13px] text-zinc-100 placeholder-zinc-500 outline-none focus:border-emerald-400/50 focus:ring-2 focus:ring-emerald-400/10 transition-all"
              />
            </div>
          </div>
        </div>

        <div className="surface-card overflow-x-auto">
          <table className="w-full text-[13px]">
            <thead className="border-b border-white/[0.07] bg-white/[0.015]">
              <tr>
                <th className="px-5 py-3.5 text-left text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Champion
                </th>
                <th className="px-3 py-3.5 text-center text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  Lane
                </th>
                {renderSortHeader("Win Rate", "win_rate")}
                {renderSortHeader("Pick %", "pick_rate")}
                {renderSortHeader(
                  "Blind Pick",
                  "blindability",
                  "How resilient this champion is against enemy counterpicks relative to their role (0–100). Higher = safer to pick early."
                )}
                <th
                  title="How much this champion's win rate swings across matchups (lower = more consistent)"
                  onClick={() => toggleSort("true_spread_pct")}
                  className="px-2.5 py-3.5 text-right text-[11px] font-medium uppercase tracking-wider text-zinc-500 cursor-pointer select-none hover:text-zinc-200 transition-colors whitespace-nowrap"
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    Matchup Swing
                    <ArrowUpDown
                      className={`w-3 h-3 transition-colors ${
                        sortKey === "true_spread_pct" ? "text-emerald-400" : "text-zinc-700"
                      }`}
                    />
                  </span>
                </th>
                <th className="px-3 py-3.5 text-left text-[11px] font-medium uppercase tracking-wider text-zinc-500 whitespace-nowrap">
                  Power Over Time
                </th>
                {renderSortHeader(
                  "Team Fit",
                  "centrality",
                  "How steady this champion's win rate stays across different teammates (0–100). Higher = fits any comp; lower = synergy-driven (swings more with specific allies)."
                )}
                {renderSortHeader("Mastery Gain", "mastery_delta")}
                {renderSortHeader("Games", "games")}
              </tr>
            </thead>
            <tbody className={`divide-y divide-white/[0.04] transition-opacity ${loading && rows.length > 0 ? "opacity-60" : "opacity-100"}`}>
              {filtered.length === 0 ? (
                <MetaEmptyOrErrorRow
                  loading={loading}
                  loadError={loadError}
                  hasRows={rows.length > 0}
                  onRetry={() => setRetryTick((t) => t + 1)}
                  onReset={resetThresholds}
                />
              ) : (
                filtered.map((c) => (
                  <tr
                    key={c.champion_id}
                    className="group hover:bg-white/[0.025] transition-colors"
                  >
                    <td className="px-4 py-3">
                      {(() => {
                        const champQuery = buildQuery({
                          start_date: filters.startDate,
                          end_date: filters.endDate,
                          tier: filters.tier,
                          region: filters.region,
                          role: c.role,
                        });
                        const prefetchPath = `/api/v1/champions/${c.champion_id}${champQuery}`;
                        return (
                          <Link
                            href={`/champions/${c.champion_id}?role=${encodeURIComponent(c.role)}`}
                            onMouseEnter={() => schedulePrefetch(prefetchPath, 100)}
                            onMouseLeave={cancelPrefetch}
                            onTouchStart={() => schedulePrefetch(prefetchPath, 0)}
                            className="flex items-center gap-3 min-w-[165px]"
                          >
                            {c.icon_url ? (
                              <img
                                src={c.icon_url}
                                alt={c.name}
                                width={36}
                                height={36}
                                loading="lazy"
                                decoding="async"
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
                        );
                      })()}
                    </td>
                    <td className="px-2 py-2.5 text-center">
                      <div
                        title={`${formatRole(c.role)}${c.role_share !== undefined ? ` · ${c.role_share.toFixed(1)}% of games` : ""}`}
                        className="inline-flex flex-col items-center gap-0.5"
                      >
                        <RoleIcon role={c.role} size={20} />
                        {c.role_share !== undefined && (
                          <span className="font-mono tabular-nums text-[10.5px] text-zinc-400 leading-none">
                            {c.role_share.toFixed(2)}
                          </span>
                        )}
                      </div>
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
                      {c.blindability === null ? (
                        <span className="font-mono text-zinc-600" title="Low sample">—</span>
                      ) : (
                        (() => {
                          const tier = formatBlindPickTier(c.blindability);
                          return (
                            <div className="flex flex-col items-end gap-0.5">
                              <span className={`font-mono tabular-nums font-semibold leading-none ${tier.cls}`}>
                                {c.blindability.toFixed(0)}/100
                              </span>
                              <span className="text-[10px] text-zinc-500 leading-none">{tier.label}</span>
                            </div>
                          );
                        })()
                      )}
                    </td>
                    <td className="px-2.5 py-3 text-right font-mono tabular-nums text-zinc-400">
                      {c.true_spread_pct === null ? <span className="text-zinc-600">—</span> : `${c.true_spread_pct.toFixed(2)}%`}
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
                    <td className="px-2.5 py-3 text-right">
                      {(() => {
                        const fit = formatTeamFitTier(c.centrality);
                        return (
                          <div className="flex flex-col items-end gap-0.5">
                            <span className={`font-mono tabular-nums font-semibold leading-none ${fit.cls}`}>
                              {c.centrality.toFixed(0)}/100
                            </span>
                            <span className="text-[10px] text-zinc-500 leading-none whitespace-nowrap">
                              {fit.label}
                            </span>
                          </div>
                        );
                      })()}
                    </td>
                    <td className="px-2.5 py-3 text-right font-mono tabular-nums">
                      {c.mastery_delta === null ? (
                        <span className="text-zinc-600">—</span>
                      ) : (
                        <span className={c.mastery_delta >= 3 ? "text-indigo-300 font-medium" : "text-zinc-400"}>
                          {c.mastery_delta >= 0 ? "+" : ""}
                          {c.mastery_delta.toFixed(1)}%
                        </span>
                      )}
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
