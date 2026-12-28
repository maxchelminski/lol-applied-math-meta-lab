"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { X } from "lucide-react";
import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChampionPicker } from "@/components/ChampionPicker";
import { FilterBar } from "@/components/FilterBar";
import { SelectMenu } from "@/components/SelectMenu";
import { apiFetch, AsyncState, buildQuery, DraftRecommendation, SpectralResponse } from "@/lib/api";
import { useFilters } from "@/lib/filters";

const CLUSTER_COLORS = [
  "#34d399",
  "#818cf8",
  "#38bdf8",
  "#fbbf24",
  "#fb7185",
  "#2dd4bf",
  "#f97316",
  "#a78bfa",
];

const ROLE_OPTIONS = [
  { value: "ALL", label: "Target: All Roles" },
  { value: "TOP", label: "Target: Top" },
  { value: "JUNGLE", label: "Target: Jungle" },
  { value: "MID", label: "Target: Mid" },
  { value: "BOT", label: "Target: Bot" },
  { value: "SUPPORT", label: "Target: Support" },
];

interface ChampionIconDotProps {
  cx?: number;
  cy?: number;
  payload?: SpectralResponse["nodes"][number];
  chartKey: string;
}

function ChampionIconDot({ cx, cy, payload, chartKey }: ChampionIconDotProps) {
  if (typeof cx !== "number" || typeof cy !== "number" || !payload) {
    return null;
  }
  const size = 24;
  const r = size / 2;
  const clipId = `clip-${chartKey}-${payload.champion_id}`;
  const ringColor = CLUSTER_COLORS[payload.cluster_id % CLUSTER_COLORS.length];

  return (
    <g className="cursor-pointer">
      <defs>
        <clipPath id={clipId}>
          <circle cx={cx} cy={cy} r={r} />
        </clipPath>
      </defs>
      <circle cx={cx} cy={cy} r={r + 1} fill="#0e1118" />
      {payload.icon_url ? (
        <image
          href={payload.icon_url}
          x={cx - r}
          y={cy - r}
          width={size}
          height={size}
          clipPath={`url(#${clipId})`}
          preserveAspectRatio="xMidYMid slice"
        />
      ) : (
        <text
          x={cx}
          y={cy + 3.5}
          textAnchor="middle"
          fill="#e4e4e7"
          fontSize={9}
          fontWeight={600}
        >
          {payload.name.slice(0, 2)}
        </text>
      )}
      <circle
        cx={cx}
        cy={cy}
        r={r}
        fill="none"
        stroke={ringColor}
        strokeWidth={1.75}
      />
    </g>
  );
}

function SpectralScatterTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: Array<{ payload?: SpectralResponse["nodes"][number] }>;
}) {
  if (!active || !payload || payload.length === 0 || !payload[0]?.payload) {
    return null;
  }
  const n = payload[0].payload;
  return (
    <div className="rounded-xl border border-white/[0.12] bg-[#0d1017] px-3 py-2.5 shadow-2xl shadow-black/80">
      <div className="flex items-center gap-2.5 mb-2">
        {n.icon_url ? (
          <img
            src={n.icon_url}
            alt={n.name}
            className="w-7 h-7 rounded-md ring-1 ring-white/15 object-cover"
          />
        ) : null}
        <div>
          <div className="text-xs font-semibold text-white">{n.name}</div>
          <div className="text-[10.5px] text-zinc-400">{n.cluster_name}</div>
        </div>
      </div>
      <div className="grid grid-cols-3 gap-3 text-[11px] font-mono tabular-nums pt-1.5 border-t border-white/[0.07]">
        <div>
          <div className="text-[9.5px] uppercase font-sans text-zinc-500">Flex</div>
          <div className="text-indigo-300 font-semibold">{n.centrality}</div>
        </div>
        <div>
          <div className="text-[9.5px] uppercase font-sans text-zinc-500">Blind</div>
          <div className="text-emerald-300 font-semibold">{n.blindability}</div>
        </div>
        <div>
          <div className="text-[9.5px] uppercase font-sans text-zinc-500">Games</div>
          <div className="text-zinc-200">{n.games.toLocaleString()}</div>
        </div>
      </div>
    </div>
  );
}

function ScoreMeter({
  label,
  value,
  accent,
}: {
  label: string;
  value: number;
  accent: string;
}) {
  const isNeutral = Math.abs(value) < 0.05;
  const pct = isNeutral ? 0 : Math.min(100, Math.max(10, 50 + value * 12));
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between text-[10px]">
        <span className="text-zinc-500 uppercase tracking-wider">{label}</span>
        <span className={`font-mono tabular-nums ${isNeutral ? "text-zinc-500" : "text-zinc-300"}`}>
          {isNeutral ? "0.0" : `${value > 0 ? "+" : ""}${value.toFixed(1)}`}
        </span>
      </div>
      <div className="h-1 w-full rounded-full bg-white/[0.06] overflow-hidden">
        {!isNeutral && (
          <div
            className="h-full rounded-full transition-all"
            style={{ width: `${pct}%`, backgroundColor: accent }}
          />
        )}
      </div>
    </div>
  );
}

export default function SpectralPage() {
  const { filters } = useFilters();
  const [tab, setTab] = useState<"draft" | "topology" | "clusters">("draft");
  const q = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
  });
  const [specReq, setSpecReq] = useState<{ key: string; state: AsyncState<SpectralResponse> }>({
    key: "",
    state: { status: "loading" },
  });
  const [allies, setAllies] = useState<number[]>([]);
  const [enemies, setEnemies] = useState<number[]>([]);
  const [targetRole, setTargetRole] = useState("ALL");
  const [recs, setRecs] = useState<DraftRecommendation[]>([]);

  useEffect(() => {
    let active = true;
    apiFetch<SpectralResponse>(`/api/v1/spectral${q}`)
      .then((data) => {
        if (active) setSpecReq({ key: q, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active) setSpecReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed to load" } });
      });
    return () => {
      active = false;
    };
  }, [q]);

  const loading = specReq.key !== q || specReq.state.status === "loading";
  const data = specReq.state.status === "ready" ? specReq.state.data : null;

  useEffect(() => {
    if (!data) return;
    apiFetch<{ recommendations: DraftRecommendation[] }>("/api/v1/draft/recommend", {
      method: "POST",
      body: JSON.stringify({
        allies,
        enemies,
        target_role: targetRole,
        start_date: filters.startDate,
        end_date: filters.endDate,
        tier: filters.tier,
        region: filters.region,
      }),
    })
      .then((r) => setRecs(r.recommendations))
      .catch(() => {});
  }, [
    allies,
    enemies,
    targetRole,
    data,
    filters.startDate,
    filters.endDate,
    filters.tier,
    filters.region,
  ]);

  const pickerChampions = useMemo(
    () =>
      (data?.nodes ?? []).map((n) => ({
        champion_id: n.champion_id,
        name: n.name,
        icon_url: n.icon_url,
        role: n.role,
      })),
    [data]
  );

  const nodeById = useMemo(() => {
    const map = new Map<number, SpectralResponse["nodes"][number]>();
    (data?.nodes ?? []).forEach((n) => map.set(n.champion_id, n));
    return map;
  }, [data]);

  const addPick = (cid: number, list: number[], setter: (v: number[]) => void) => {
    if (!list.includes(cid) && list.length < 5) {
      setter([...list, cid]);
    }
  };

  const excludedIds = [...allies, ...enemies];

  return (
    <div className="min-h-screen bg-[#07090e]">
      <FilterBar showRole={false} />
      <main className="max-w-[1380px] mx-auto px-5 sm:px-8 py-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">
              Draft Builder &amp; Team Comps
            </h1>
            <p className="text-[13px] text-zinc-400 mt-1">
              See which champions work well together and get transparent pick suggestions for your draft
            </p>
          </div>

          <div className="inline-flex rounded-xl bg-[#0e1118] border border-white/[0.07] p-1 text-xs">
            {[
              { id: "draft", label: "Draft Picks" },
              { id: "topology", label: "Synergy Map" },
              { id: "clusters", label: "Comp Groups" },
            ].map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id as "draft" | "topology" | "clusters")}
                className={`px-3.5 py-1.5 rounded-lg font-medium transition-all cursor-pointer focus:outline-none ${
                  tab === t.id
                    ? "bg-[#141824] text-white ring-1 ring-white/[0.08]"
                    : "text-zinc-400 hover:text-zinc-100"
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>

        {loading || !data ? (
          <div className="py-24 text-center text-zinc-500 text-sm">
            Computing eigendecomposition…
          </div>
        ) : tab === "draft" ? (
          <section className="surface-card p-6 space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-5 border-b border-white/[0.07]">
              <div>
                <h2 className="text-[16px] font-semibold text-white">
                  5v5 Draft Board
                </h2>
                <p className="text-xs text-zinc-500 mt-0.5">
                  Ranks picks by expected win-rate gain: ally synergy + enemy matchups + champion base win rate + blind safety.
                </p>
              </div>
              <SelectMenu
                value={targetRole}
                options={ROLE_OPTIONS}
                onChange={setTargetRole}
                className="w-48"
              />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
              {/* Blue Side (Allies) */}
              <div className="rounded-xl bg-[#07090e] border border-emerald-500/20 p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full bg-emerald-400" />
                    <span className="text-xs font-semibold uppercase tracking-wider text-emerald-300">
                      Blue Side · Allies ({allies.length}/5)
                    </span>
                  </div>
                  {allies.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setAllies([])}
                      className="text-[11px] text-zinc-500 hover:text-zinc-200 transition-colors cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>

                <ChampionPicker
                  champions={pickerChampions}
                  value={undefined}
                  excludeIds={excludedIds}
                  onSelect={(id) => addPick(id, allies, setAllies)}
                  placeholder={
                    allies.length >= 5 ? "Allies team full" : "Add ally champion…"
                  }
                  className="w-full"
                />

                <div className="flex flex-wrap gap-2 min-h-[42px]">
                  {allies.length === 0 ? (
                    <span className="text-xs text-zinc-600 self-center">
                      No allies selected yet.
                    </span>
                  ) : (
                    allies.map((cid) => {
                      const n = nodeById.get(cid);
                      if (!n) return null;
                      return (
                        <span
                          key={cid}
                          className="inline-flex items-center gap-2 rounded-lg bg-[#141824] border border-emerald-400/25 pl-1.5 pr-2 py-1 text-xs text-zinc-100"
                        >
                          {n.icon_url ? (
                            <img
                              src={n.icon_url}
                              alt={n.name}
                              className="w-6 h-6 rounded-md object-cover"
                            />
                          ) : null}
                          <span className="font-medium">{n.name}</span>
                          <button
                            type="button"
                            onClick={() => setAllies(allies.filter((x) => x !== cid))}
                            className="text-zinc-500 hover:text-white transition-colors cursor-pointer"
                            aria-label={`Remove ${n.name}`}
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </span>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Red Side (Enemies) */}
              <div className="rounded-xl bg-[#07090e] border border-rose-500/20 p-5 space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="h-2 w-2 rounded-full bg-rose-400" />
                    <span className="text-xs font-semibold uppercase tracking-wider text-rose-300">
                      Red Side · Enemies ({enemies.length}/5)
                    </span>
                  </div>
                  {enemies.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setEnemies([])}
                      className="text-[11px] text-zinc-500 hover:text-zinc-200 transition-colors cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>

                <ChampionPicker
                  champions={pickerChampions}
                  value={undefined}
                  excludeIds={excludedIds}
                  onSelect={(id) => addPick(id, enemies, setEnemies)}
                  placeholder={
                    enemies.length >= 5 ? "Enemies team full" : "Add enemy champion…"
                  }
                  className="w-full"
                />

                <div className="flex flex-wrap gap-2 min-h-[42px]">
                  {enemies.length === 0 ? (
                    <span className="text-xs text-zinc-600 self-center">
                      No enemies selected yet.
                    </span>
                  ) : (
                    enemies.map((cid) => {
                      const n = nodeById.get(cid);
                      if (!n) return null;
                      return (
                        <span
                          key={cid}
                          className="inline-flex items-center gap-2 rounded-lg bg-[#141824] border border-rose-400/25 pl-1.5 pr-2 py-1 text-xs text-zinc-100"
                        >
                          {n.icon_url ? (
                            <img
                              src={n.icon_url}
                              alt={n.name}
                              className="w-6 h-6 rounded-md object-cover"
                            />
                          ) : null}
                          <span className="font-medium">{n.name}</span>
                          <button
                            type="button"
                            onClick={() => setEnemies(enemies.filter((x) => x !== cid))}
                            className="text-zinc-500 hover:text-white transition-colors cursor-pointer"
                            aria-label={`Remove ${n.name}`}
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </span>
                      );
                    })
                  )}
                </div>
              </div>
            </div>

            {/* Ranked Candidate Cards */}
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-3">
                Recommended Picks
              </h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                {recs.map((r) => (
                  <Link
                    key={r.champion_id}
                    href={`/champions/${r.champion_id}`}
                    className="rounded-xl bg-[#07090e] border border-white/[0.07] hover:border-emerald-400/40 p-4 transition-all space-y-3.5 group"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-3 min-w-0">
                        {r.icon_url ? (
                          <img
                            src={r.icon_url}
                            alt={r.name}
                            className="w-10 h-10 rounded-lg ring-1 ring-white/10 object-cover bg-[#141824] shrink-0"
                          />
                        ) : (
                          <div className="w-10 h-10 rounded-lg ring-1 ring-white/10 bg-[#141824] shrink-0" />
                        )}
                        <div className="min-w-0">
                          <div className="text-sm font-semibold text-white group-hover:text-emerald-300 transition-colors truncate">
                            {r.name}
                          </div>
                          <div className="text-[11px] text-zinc-500 truncate">
                            {r.role}
                          </div>
                        </div>
                      </div>
                      <span
                        className={`text-sm font-mono tabular-nums font-semibold shrink-0 ${
                          r.total_score >= 0 ? "text-emerald-400" : "text-rose-400"
                        }`}
                      >
                        {r.total_score >= 0 ? "+" : ""}
                        {r.total_score.toFixed(2)}
                      </span>
                    </div>

                    <div className="space-y-2 pt-3 border-t border-white/[0.05]">
                      <ScoreMeter label="Synergy" value={r.synergy_score} accent="#34d399" />
                      <ScoreMeter label="Matchup" value={r.counter_score} accent="#fb7185" />
                      <ScoreMeter label="Base WR" value={r.base_wr_delta} accent="#818cf8" />
                      <ScoreMeter label="Blind" value={r.blind_bonus} accent="#fbbf24" />
                    </div>
                  </Link>
                ))}
              </div>
            </div>
          </section>
        ) : tab === "topology" ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <section className="surface-card p-6">
              <h2 className="text-[15px] font-semibold text-white">
                Synergy Map
              </h2>
              <p className="text-xs text-zinc-500 mt-0.5 mb-4">
                Champions closer together tend to win more when picked on the same team.
              </p>
              <div className="h-[400px] w-full">
                <ResponsiveContainer width="100%" height={400}>
                  <ScatterChart margin={{ top: 18, right: 20, left: -8, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                    <XAxis
                      type="number"
                      dataKey="fiedler"
                      name="Comp Style Axis 1"
                      domain={["dataMin - 0.06", "dataMax + 0.06"]}
                      stroke="#71717a"
                      fontSize={11}
                      tickFormatter={(v: number) => v.toFixed(2)}
                    />
                    <YAxis
                      type="number"
                      dataKey="dim3"
                      name="Comp Style Axis 2"
                      domain={["dataMin - 0.06", "dataMax + 0.06"]}
                      stroke="#71717a"
                      fontSize={11}
                      tickFormatter={(v: number) => v.toFixed(2)}
                    />
                    <Tooltip
                      cursor={{ strokeDasharray: "3 3", stroke: "rgba(255,255,255,0.18)" }}
                      content={<SpectralScatterTooltip />}
                    />
                    <Scatter
                      data={data.nodes}
                      shape={(props: unknown) => (
                        <ChampionIconDot
                          {...(props as Omit<ChampionIconDotProps, "chartKey">)}
                          chartKey="fiedler"
                        />
                      )}
                    />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </section>

            <section className="surface-card p-6">
              <h2 className="text-[15px] font-semibold text-white">
                Team Fit vs Popularity
              </h2>
              <p className="text-xs text-zinc-500 mt-0.5 mb-4">
                Higher score (0–100) means a champion works well alongside many different teammates.
              </p>
              <div className="h-[400px] w-full">
                <ResponsiveContainer width="100%" height={400}>
                  <ScatterChart margin={{ top: 18, right: 20, left: -8, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                    <XAxis
                      type="number"
                      dataKey="games"
                      name="Games"
                      domain={[
                        (min: number) => Math.max(0, Math.floor(min - 80)),
                        (max: number) => Math.ceil(max + 80),
                      ]}
                      stroke="#71717a"
                      fontSize={11}
                    />
                    <YAxis
                      type="number"
                      dataKey="centrality"
                      name="Draft Flex"
                      domain={[
                        (min: number) => Math.max(0, Math.floor(min - 6)),
                        104,
                      ]}
                      stroke="#71717a"
                      fontSize={11}
                    />
                    <Tooltip
                      cursor={{ strokeDasharray: "3 3", stroke: "rgba(255,255,255,0.18)" }}
                      content={<SpectralScatterTooltip />}
                    />
                    <Scatter
                      data={data.nodes}
                      shape={(props: unknown) => (
                        <ChampionIconDot
                          {...(props as Omit<ChampionIconDotProps, "chartKey">)}
                          chartKey="flex"
                        />
                      )}
                    />
                  </ScatterChart>
                </ResponsiveContainer>
              </div>
            </section>
          </div>
        ) : (
          <div className="space-y-4">
            <p className="text-[13px] text-zinc-400">
              Groups of champions that naturally pair well together in the selected date range.
            </p>
            <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
              {data.clusters.map((cl) => (
                <div key={cl.cluster_id} className="surface-card p-6 space-y-4">
                  <div className="flex items-center justify-between gap-3">
                    <span className="flex items-center gap-2.5 text-[15px] font-semibold text-white">
                      <span
                        className="w-2.5 h-2.5 rounded-full shrink-0"
                        style={{
                          backgroundColor:
                            CLUSTER_COLORS[cl.cluster_id % CLUSTER_COLORS.length],
                        }}
                      />
                      {cl.name}
                    </span>
                    <span
                      className={`px-2 py-0.5 rounded-md text-xs font-mono tabular-nums font-semibold ring-1 ${
                        cl.avg_wr > 50.05
                          ? "text-emerald-300 bg-emerald-500/10 ring-emerald-500/20"
                          : cl.avg_wr < 49.95
                          ? "text-rose-300 bg-rose-500/10 ring-rose-500/20"
                          : "text-zinc-300 bg-white/[0.04] ring-white/[0.08]"
                      }`}
                    >
                      {cl.avg_wr.toFixed(1)}% WR
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {cl.champions.map((champName) => (
                      <span
                        key={champName}
                        className="px-2.5 py-1 rounded-lg bg-[#07090e] border border-white/[0.06] text-xs text-zinc-300"
                      >
                        {champName}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
