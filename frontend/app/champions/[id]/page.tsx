"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ArrowLeft } from "lucide-react";
import { FilterBar } from "@/components/FilterBar";
import { ItemWPATable } from "@/components/ItemWPATable";
import { apiFetch, buildQuery, ChampionDetailResponse, ItemSlotRow, PairRow } from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatRole, formatScalingLabel } from "@/lib/labels";

function deltaColor(v: number): string {
  if (v >= 0.9) return "text-emerald-400";
  if (v > 0) return "text-emerald-300/90";
  if (v <= -0.9) return "text-rose-400";
  if (v < 0) return "text-rose-300/90";
  return "text-zinc-400";
}

function PairCard({
  title,
  subtitle,
  rows,
  champId,
  linkMatchup,
}: {
  title: string;
  subtitle: string;
  rows: PairRow[];
  champId: number;
  linkMatchup?: boolean;
}) {
  const maxAbs = useMemo(
    () => Math.max(1, ...rows.map((r) => Math.abs(r.delta))),
    [rows]
  );

  return (
    <section className="surface-card p-5">
      <h2 className="text-[14px] font-semibold text-white">{title}</h2>
      <p className="text-xs text-zinc-500 mt-0.5 mb-4">{subtitle}</p>
      <div className="space-y-1.5">
        {rows.length === 0 ? (
          <p className="text-xs text-zinc-500 py-10 text-center">
            Not enough games in selected range.
          </p>
        ) : (
          rows.map((r) => {
            const barWidth = Math.min(100, (Math.abs(r.delta) / maxAbs) * 100);
            const positive = r.delta >= 0;
            return (
              <Link
                key={r.champion_id}
                href={
                  linkMatchup
                    ? `/matchups/${champId}/${r.champion_id}`
                    : `/champions/${r.champion_id}`
                }
                className="block rounded-xl px-2.5 py-2 hover:bg-white/[0.035] transition-colors group"
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    {r.icon_url ? (
                      <img
                        src={r.icon_url}
                        alt={r.name}
                        className="w-8 h-8 rounded-lg ring-1 ring-white/10 object-cover bg-[#141824] shrink-0"
                      />
                    ) : (
                      <div className="w-8 h-8 rounded-lg ring-1 ring-white/10 bg-[#141824] flex items-center justify-center text-[10px] font-semibold text-zinc-400 shrink-0">
                        {r.name.slice(0, 2)}
                      </div>
                    )}
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium text-zinc-100 group-hover:text-emerald-300 transition-colors truncate">
                        {r.name}
                      </div>
                      <div className="text-[11px] font-mono tabular-nums text-zinc-500">
                        {r.games.toLocaleString()} games
                      </div>
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div
                      className={`text-[13px] font-mono tabular-nums font-semibold ${deltaColor(
                        r.delta
                      )}`}
                    >
                      {r.delta >= 0 ? "+" : ""}
                      {r.delta.toFixed(2)}%
                    </div>
                    <div className="text-[11px] font-mono tabular-nums text-zinc-500">
                      {r.win_rate.toFixed(1)}% WR
                    </div>
                  </div>
                </div>
                <div className="mt-1.5 h-[3px] w-full rounded-full bg-white/[0.04] overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${
                      positive ? "bg-emerald-400/70" : "bg-rose-400/70"
                    }`}
                    style={{ width: `${barWidth}%` }}
                  />
                </div>
              </Link>
            );
          })
        )}
      </div>
    </section>
  );
}

interface ChampionItemsResponse {
  item_slots: ItemSlotRow[];
  conditioned_matches?: number | null;
  total_matches?: number | null;
}

export default function ChampionDetailPage() {
  const params = useParams<{ id: string }>();
  const champId = Number(params.id);
  const { filters } = useFilters();
  const [context, setContext] = useState("all");
  const [selectedItems, setSelectedItems] = useState<Record<number, number>>({});
  const [showRawScaling, setShowRawScaling] = useState(false);
  const [rightTab, setRightTab] = useState<"spread" | "mastery">("spread");
  const [data, setData] = useState<ChampionDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [itemSlots, setItemSlots] = useState<ItemSlotRow[]>([]);
  const [itemsLoading, setItemsLoading] = useState(false);
  const [conditionedMatches, setConditionedMatches] = useState<number | null>(null);
  const lastMainKeyRef = useRef<string | null>(null);

  const selectedParam = useMemo(
    () =>
      Object.entries(selectedItems)
        .sort(([a], [b]) => Number(a) - Number(b))
        .map(([slot, itemId]) => `${slot}:${itemId}`)
        .join(","),
    [selectedItems]
  );

  // Reset selected items when navigating to a different champion
  useEffect(() => {
    setSelectedItems({});
    setConditionedMatches(null);
  }, [champId]);

  // 1) Main champion data (depends ONLY on champId and global filters)
  useEffect(() => {
    if (!champId) return;
    let active = true;
    setLoading(true);
    const q = buildQuery({
      start_date: filters.startDate,
      end_date: filters.endDate,
      tier: filters.tier,
      region: filters.region,
      role: filters.role,
    });
    apiFetch<ChampionDetailResponse>(`/api/v1/champions/${champId}${q}`)
      .then((res) => {
        if (!active) return;
        setData(res);
        // Sync initial item matrix only when no context/selection override is active
        if (context === "all" && !selectedParam) {
          setItemSlots(res.item_slots);
          setConditionedMatches(null);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
    // Intentionally scoped to champId and global filters only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [champId, filters]);

  // 2) Scoped item matrix data (refreshes ONLY the matrix on context or item selection change)
  useEffect(() => {
    if (!champId) return;
    const mainKey = `${champId}|${filters.startDate}|${filters.endDate}|${filters.tier}|${filters.region}|${filters.role}`;
    const mainKeyChanged = lastMainKeyRef.current !== mainKey;
    lastMainKeyRef.current = mainKey;

    // On fresh main load with default context & no selections, effect #1 already populates itemSlots
    if (mainKeyChanged && context === "all" && !selectedParam) {
      return;
    }

    let active = true;
    setItemsLoading(true);
    const q = buildQuery({
      start_date: filters.startDate,
      end_date: filters.endDate,
      tier: filters.tier,
      region: filters.region,
      role: filters.role,
      context,
      selected: selectedParam || undefined,
    });
    apiFetch<ChampionItemsResponse>(`/api/v1/champions/${champId}/items${q}`)
      .then((res) => {
        if (!active) return;
        setItemSlots(res.item_slots);
        setConditionedMatches(
          selectedParam
            ? res.conditioned_matches ?? res.total_matches ?? null
            : null
        );
      })
      .catch(() => {})
      .finally(() => {
        if (active) setItemsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [champId, filters, context, selectedParam]);

  const handleToggleItem = (slotIndex: number, itemId: number) => {
    setSelectedItems((prev) => {
      if (prev[slotIndex] === itemId) {
        const next = { ...prev };
        delete next[slotIndex];
        return next;
      }
      return { ...prev, [slotIndex]: itemId };
    });
  };

  const handleClearSelected = () => {
    setSelectedItems({});
    setConditionedMatches(null);
  };

  const roleSpreadData = data
    ? Object.entries(data.champion.role_spreads || {}).map(([role, sigma]) => ({
        role: role === "SUPPORT" ? "SUP" : role === "JUNGLE" ? "JNG" : role,
        sigma,
      }))
    : [];

  return (
    <div className="min-h-screen bg-[#07090e]">
      <FilterBar />
      <main className="max-w-[1380px] mx-auto px-5 sm:px-8 py-7 space-y-6">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 hover:text-white transition-colors"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          All Champions
        </Link>

        {data === null ? (
          <div className="py-24 text-center text-zinc-500 text-sm">
            Loading champion analytics…
          </div>
        ) : (
          <div className={`space-y-6 transition-opacity ${loading ? "opacity-70" : "opacity-100"}`}>
            {/* Champion Splash Hero Card */}
            <section className="surface-card relative overflow-hidden">
              {data.champion.key && (
                <img
                  src={`https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${data.champion.key}_0.jpg`}
                  alt=""
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 w-full h-full object-cover object-[50%_22%] opacity-25"
                />
              )}
              <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#0e1118] via-[#0e1118]/90 to-[#0e1118]/50" />

              <div className="relative p-6 sm:p-7 flex flex-col xl:flex-row xl:items-center justify-between gap-6">
                <div className="flex items-center gap-5">
                  {data.champion.icon_url ? (
                    <img
                      src={data.champion.icon_url}
                      alt={data.champion.name}
                      className="w-[72px] h-[72px] rounded-2xl ring-1 ring-white/15 shadow-xl object-cover bg-[#141824] shrink-0"
                    />
                  ) : (
                    <div className="w-[72px] h-[72px] rounded-2xl ring-1 ring-white/15 bg-[#141824] flex items-center justify-center text-lg font-semibold text-zinc-300 shrink-0">
                      {data.champion.name.slice(0, 2)}
                    </div>
                  )}
                  <div>
                    <h1 className="text-3xl font-semibold tracking-tight text-white">
                      {data.champion.name}
                    </h1>
                    <div className="flex flex-wrap items-center gap-2 mt-2.5 text-xs">
                      <span className="px-2.5 py-0.5 rounded-md bg-white/[0.06] text-zinc-200 ring-1 ring-white/[0.09]">
                        {formatRole(data.champion.role)}
                      </span>
                      <span className="px-2.5 py-0.5 rounded-md bg-emerald-500/10 text-emerald-300 ring-1 ring-emerald-500/20">
                        Scaling: {formatScalingLabel(data.champion.scaling_archetype)}
                      </span>
                      <span className="text-zinc-400 font-mono tabular-nums ml-1">
                        {data.champion.games.toLocaleString()} games
                      </span>
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
                  {[
                    {
                      label: "Win Rate",
                      value: `${data.champion.win_rate.toFixed(2)}%`,
                      cls:
                        data.champion.win_rate >= 50
                          ? "text-emerald-400"
                          : "text-rose-400",
                    },
                    {
                      label: "Counter Risk",
                      value: `${data.champion.counter_risk_pct.toFixed(0)}%`,
                      cls:
                        data.champion.counter_risk_pct <= 45
                          ? "text-emerald-400"
                          : "text-amber-300",
                    },
                    {
                      label: "True Spread σ",
                      value: `${data.champion.true_spread_pct.toFixed(2)}%`,
                      cls: "text-white",
                    },
                    {
                      label: "Draft Flex",
                      value: data.champion.centrality.toFixed(0),
                      cls: "text-indigo-300",
                      title:
                        "Eigenvector Centrality (0–100): measures how many high-synergy team comps this champion fits into",
                    },
                    {
                      label: "Mastery Δ",
                      value: `${data.champion.mastery_delta >= 0 ? "+" : ""}${data.champion.mastery_delta.toFixed(1)}%`,
                      cls:
                        data.champion.mastery_delta >= 0
                          ? "text-emerald-300"
                          : "text-rose-300",
                    },
                  ].map((kpi) => (
                    <div
                      key={kpi.label}
                      title={kpi.title}
                      className="rounded-xl bg-[#07090e]/75 backdrop-blur-sm border border-white/[0.07] px-4 py-3 text-right min-w-[112px]"
                    >
                      <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500 whitespace-nowrap">
                        {kpi.label === "True Spread σ" ? (
                          <>True Spread <span className="normal-case">σ</span></>
                        ) : (
                          kpi.label
                        )}
                      </div>
                      <div
                        className={`text-lg font-mono tabular-nums font-semibold mt-1 ${kpi.cls}`}
                      >
                        {kpi.value}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </section>

            {/* Item WPA Table */}
            <ItemWPATable
              slots={itemSlots}
              context={context}
              onContextChange={setContext}
              showContextBar={true}
              selectedItems={selectedItems}
              onToggleItem={handleToggleItem}
              onClearSelected={handleClearSelected}
              loading={itemsLoading}
              conditionedMatches={conditionedMatches}
            />

            {/* Runes WPA Card */}
            {(data.runes.keystones.length > 0 ||
              data.runes.secondary_trees.length > 0) && (
              <section className="surface-card p-6">
                <div className="pb-4 border-b border-white/[0.07]">
                  <h2 className="text-[15px] font-semibold text-white">Runes WPA</h2>
                  <p className="text-xs text-zinc-500 mt-0.5">
                    Regularized win probability added across keystone and secondary rune trees.
                  </p>
                </div>
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 pt-5">
                  <div>
                    <h3 className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mb-3">
                      Keystones
                    </h3>
                    <div className="space-y-2">
                      {data.runes.keystones.map((k) => (
                        <div
                          key={k.id}
                          className="flex items-center justify-between gap-3 rounded-xl bg-[#07090e] border border-white/[0.07] px-3.5 py-2.5 text-xs"
                        >
                          <span className="text-zinc-100 font-medium truncate">
                            {k.name}
                          </span>
                          <div className="flex items-center gap-3 shrink-0 font-mono tabular-nums">
                            <span className={`font-semibold ${deltaColor(k.wpa)}`}>
                              {k.wpa >= 0 ? "+" : ""}
                              {k.wpa.toFixed(2)}%
                            </span>
                            <span className="text-zinc-500 w-11 text-right">
                              {k.pick_rate.toFixed(1)}%
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                  <div>
                    <h3 className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mb-3">
                      Secondary Trees
                    </h3>
                    <div className="space-y-2">
                      {data.runes.secondary_trees.map((t) => (
                        <div
                          key={t.id}
                          className="flex items-center justify-between gap-3 rounded-xl bg-[#07090e] border border-white/[0.07] px-3.5 py-2.5 text-xs"
                        >
                          <span className="text-zinc-100 font-medium truncate">
                            {t.name}
                          </span>
                          <div className="flex items-center gap-3 shrink-0 font-mono tabular-nums">
                            <span className={`font-semibold ${deltaColor(t.wpa)}`}>
                              {t.wpa >= 0 ? "+" : ""}
                              {t.wpa.toFixed(2)}%
                            </span>
                            <span className="text-zinc-500 w-11 text-right">
                              {t.pick_rate.toFixed(1)}%
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              </section>
            )}

            {/* 2-Column Analytical Row */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <section className="surface-card p-6">
                <div className="flex items-start justify-between gap-3 mb-4">
                  <div>
                    <h2 className="text-[15px] font-semibold text-white">
                      Power Curve (ΔWP / min)
                    </h2>
                    <p className="text-xs text-zinc-500 mt-0.5">
                      Role-baseline centered velocity · Shape:{" "}
                      <span className="text-zinc-200">
                        {formatScalingLabel(data.scaling.archetype)}
                      </span>
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowRawScaling((v) => !v)}
                    className={`text-xs px-3 py-1.5 rounded-lg ring-1 transition-all cursor-pointer ${
                      showRawScaling
                        ? "ring-indigo-400/40 bg-indigo-400/10 text-indigo-300"
                        : "ring-white/[0.08] text-zinc-400 hover:text-zinc-100"
                    }`}
                  >
                    {showRawScaling ? "Hide raw WR" : "Compare raw WR"}
                  </button>
                </div>
                <div className="h-[260px] w-full">
                  <ResponsiveContainer width="100%" height={260}>
                    <AreaChart
                      data={data.scaling.points}
                      margin={{ top: 10, right: 12, left: -12, bottom: 0 }}
                    >
                      <defs>
                        <linearGradient id="powerCurveGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#34d399" stopOpacity={0.28} />
                          <stop offset="95%" stopColor="#34d399" stopOpacity={0.01} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                      <XAxis
                        dataKey="minute"
                        stroke="#71717a"
                        fontSize={11}
                        tickFormatter={(m) => `${m}m`}
                      />
                      <YAxis
                        stroke="#71717a"
                        fontSize={11}
                        tickFormatter={(v) => `${v > 0 ? "+" : ""}${v}%`}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#141824",
                          border: "1px solid rgba(255,255,255,0.1)",
                          borderRadius: 10,
                          fontSize: 12,
                        }}
                        labelFormatter={(m) => `Minute ${m}`}
                      />
                      <ReferenceLine
                        y={0}
                        stroke="rgba(255,255,255,0.22)"
                        label={{
                          value: "0.0%/min",
                          position: "insideTopRight",
                          fill: "#71717a",
                          fontSize: 10,
                        }}
                      />
                      <Area
                        type="monotone"
                        dataKey="power_per_min"
                        name="ΔWP / min (%)"
                        stroke="#34d399"
                        fill="url(#powerCurveGrad)"
                        strokeWidth={2.2}
                      />
                      {showRawScaling && (
                        <Area
                          type="monotone"
                          dataKey="raw_length_delta"
                          name="Raw WR-by-length %"
                          stroke="#818cf8"
                          fill="transparent"
                          strokeDasharray="4 4"
                          strokeWidth={1.7}
                        />
                      )}
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </section>

              <section className="surface-card p-6">
                <div className="flex items-start justify-between gap-3 mb-4">
                  <div>
                    <h2 className="text-[15px] font-semibold text-white">
                      {rightTab === "spread"
                        ? "Cross-Role Sensitivity (True σ)"
                        : "Skill Curve / Mastery Δ"}
                    </h2>
                    <p className="text-xs text-zinc-500 mt-0.5">
                      {rightTab === "spread"
                        ? "Which opposing roles swing this champion's win rate the most"
                        : `Floor ${data.mastery.floor_wr.toFixed(1)}% → Ceiling ${data.mastery.ceiling_wr.toFixed(1)}% (${data.mastery.mastery_delta >= 0 ? "+" : ""}${data.mastery.mastery_delta.toFixed(1)}%)`}
                    </p>
                  </div>
                  <div className="inline-flex rounded-lg bg-[#07090e] ring-1 ring-white/[0.08] p-0.5 text-xs shrink-0">
                    <button
                      type="button"
                      onClick={() => setRightTab("spread")}
                      className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${
                        rightTab === "spread"
                          ? "bg-[#141824] text-white"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      5-Role σ
                    </button>
                    <button
                      type="button"
                      onClick={() => setRightTab("mastery")}
                      className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${
                        rightTab === "mastery"
                          ? "bg-[#141824] text-white"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      Mastery
                    </button>
                  </div>
                </div>
                <div className="h-[260px] w-full">
                  <ResponsiveContainer width="100%" height={260}>
                    {rightTab === "spread" ? (
                      <BarChart
                        data={roleSpreadData}
                        margin={{ top: 10, right: 12, left: -12, bottom: 0 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                        <XAxis dataKey="role" stroke="#71717a" fontSize={11} />
                        <YAxis
                          stroke="#71717a"
                          fontSize={11}
                          tickFormatter={(v) => `${v}%`}
                          domain={[0, (dataMax: number) => Math.max(0.5, Math.ceil(dataMax * 1.25 * 2) / 2)]}
                        />
                        <Tooltip
                          contentStyle={{
                            backgroundColor: "#141824",
                            border: "1px solid rgba(255,255,255,0.1)",
                            borderRadius: 10,
                            fontSize: 12,
                          }}
                        />
                        <Bar
                          dataKey="sigma"
                          name="True Spread σ (%)"
                          fill="#818cf8"
                          radius={[6, 6, 0, 0]}
                        />
                      </BarChart>
                    ) : (
                      <BarChart
                        data={data.mastery.buckets}
                        margin={{ top: 10, right: 12, left: -12, bottom: 0 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                        <XAxis dataKey="bucket" stroke="#71717a" fontSize={11} />
                        <YAxis
                          domain={[40, 62]}
                          stroke="#71717a"
                          fontSize={11}
                          tickFormatter={(v) => `${v}%`}
                        />
                        <Tooltip
                          contentStyle={{
                            backgroundColor: "#141824",
                            border: "1px solid rgba(255,255,255,0.1)",
                            borderRadius: 10,
                            fontSize: 12,
                          }}
                        />
                        <ReferenceLine y={50} stroke="rgba(255,255,255,0.22)" />
                        <Bar
                          dataKey="win_rate"
                          name="Win Rate %"
                          fill="#a78bfa"
                          radius={[6, 6, 0, 0]}
                        />
                      </BarChart>
                    )}
                  </ResponsiveContainer>
                </div>
              </section>
            </div>

            {/* 3-Column Matchups & Synergies */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <PairCard
                title="Best Synergies"
                subtitle="Odds-ratio normalized ally delta"
                rows={data.synergies}
                champId={champId}
              />
              <PairCard
                title="Strong Against (Lane)"
                subtitle="Click any matchup for deep dive"
                rows={data.counters_strong}
                champId={champId}
                linkMatchup
              />
              <PairCard
                title="Weak Against (Lane)"
                subtitle="Worst regularized lane matchups"
                rows={data.counters_weak}
                champId={champId}
                linkMatchup
              />
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
