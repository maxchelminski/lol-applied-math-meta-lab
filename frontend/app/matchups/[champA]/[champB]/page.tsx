"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { Loader2 } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ChampionPicker } from "@/components/ChampionPicker";
import { FilterBar } from "@/components/FilterBar";
import { ItemWPATable } from "@/components/ItemWPATable";
import { RoleIcon } from "@/components/RoleIcon";
import { apiFetch, AsyncState, buildQuery, ChampionMetaRow, ItemSlotRow, ScalingPoint } from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatScalingLabel } from "@/lib/labels";

const ROLE_PILLS = [
  { value: "TOP", title: "Top" },
  { value: "JUNGLE", title: "Jungle" },
  { value: "MID", title: "Mid" },
  { value: "BOT", title: "Bot" },
  { value: "SUPPORT", title: "Support" },
] as const;

const TIER_SHORT: Record<string, string> = {
  IRON: "Iron",
  BRONZE: "Brz",
  SILVER: "Slv",
  GOLD: "Gld",
  PLATINUM: "Plt",
  EMERALD: "Emr",
  DIAMOND: "Dia",
  MASTER: "Mst",
  GRANDMASTER: "GM",
  CHALLENGER: "Chl",
};

interface MatchupResponse {
  champ_a: { id: number; key?: string; name: string; icon_url: string };
  champ_b: { id: number; key?: string; name: string; icon_url: string };
  summary: {
    games: number;
    win_rate: number;
    expected_wr: number;
    raw_delta: number;
    shrunk_delta: number;
  };
  scaling_a: { archetype: string; points: ScalingPoint[] };
  scaling_b: { archetype: string; points: ScalingPoint[] };
  item_slots: ItemSlotRow[];
  tier_breakdown: { tier: string; games: number; win_rate: number }[];
}

function SplashBackdrop({ keyA, keyB }: { keyA?: string; keyB?: string }) {
  return (
    <div className="pointer-events-none absolute inset-0 overflow-hidden rounded-[14px] grid grid-cols-2">
      {[
        { key: keyA, grad: "bg-gradient-to-r from-[#0e1118]/40 via-[#0e1118]/80 to-[#0e1118]" },
        { key: keyB, grad: "bg-gradient-to-l from-[#0e1118]/40 via-[#0e1118]/80 to-[#0e1118]" },
      ].map((s, idx) => (
        <div key={idx} className="relative overflow-hidden">
          {s.key && (
            <img
              src={`https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${s.key}_0.jpg`}
              alt=""
              aria-hidden="true"
              className="w-full h-full object-cover object-[50%_20%] opacity-25"
            />
          )}
          <div className={`absolute inset-0 ${s.grad}`} />
        </div>
      ))}
    </div>
  );
}

function MatchupSideControls({
  side,
  champ,
  scalingArchetype,
  role,
  onRoleChange,
  champions,
  allChampions,
  value,
  excludeId,
  onSelectChampion,
}: {
  side: "A" | "B";
  champ?: { name: string; icon_url: string };
  scalingArchetype?: string;
  role: string;
  onRoleChange: (nextRole: string) => void;
  champions: { champion_id: number; name: string; icon_url: string }[];
  allChampions: { champion_id: number; name: string; icon_url: string }[];
  value: number;
  excludeId: number;
  onSelectChampion: (id: number) => void;
}) {
  const isA = side === "A";
  const ringCls = isA ? "ring-emerald-400/30" : "ring-rose-400/30";
  const textCls = isA ? "text-emerald-300" : "text-rose-300";
  const pillCls = isA
    ? "bg-emerald-500/20 ring-1 ring-emerald-400/40"
    : "bg-rose-500/20 ring-1 ring-rose-400/40";
  const icon = champ?.icon_url ? (
    <img src={champ.icon_url} alt={champ.name} className={`w-16 h-16 rounded-2xl ring-1 ${ringCls} bg-[#141824] object-cover shrink-0`} />
  ) : (
    <div className="w-16 h-16 rounded-2xl ring-1 ring-white/10 bg-[#141824] shrink-0" />
  );
  return (
    <div className={`flex flex-col items-center ${isA ? "lg:items-start" : "lg:items-end"} gap-3 w-full lg:w-[270px]`}>
      <div className="flex items-center gap-3.5">
        {isA && icon}
        <div className={isA ? "" : "text-right"}>
          <div className="text-xl font-semibold text-white">{champ?.name ?? `Champion ${side}`}</div>
          <div className={`text-xs ${textCls} mt-0.5`}>{scalingArchetype ? formatScalingLabel(scalingArchetype) : "—"}</div>
        </div>
        {!isA && icon}
      </div>
      <div className="inline-flex w-full rounded-lg bg-[#07090e]/85 border border-white/[0.07] p-0.5 gap-0.5">
        {ROLE_PILLS.map((r) => {
          const active = role === r.value;
          return (
            <button
              key={r.value}
              type="button"
              title={r.title}
              aria-label={r.title}
              aria-pressed={active}
              onClick={() => onRoleChange(r.value)}
              className={`flex-1 flex items-center justify-center py-1.5 rounded-md transition-all cursor-pointer ${
                active ? pillCls : "hover:bg-white/[0.04]"
              }`}
            >
              <RoleIcon
                role={r.value}
                size={18}
                className={active ? "opacity-100 brightness-125" : "opacity-45 hover:opacity-80"}
              />
            </button>
          );
        })}
      </div>
      <ChampionPicker
        champions={champions}
        allChampions={allChampions}
        value={value}
        excludeIds={[excludeId]}
        onSelect={onSelectChampion}
        placeholder={`Select champion ${side}…`}
        className="w-full"
      />
    </div>
  );
}

function MatchupSummaryStrip({ data }: { data: MatchupResponse | null }) {
  const wr = data?.summary.win_rate ?? 50;
  const delta = data?.summary.shrunk_delta ?? 0;
  const cards = [
    { label: "Actual WR", value: data ? `${wr.toFixed(1)}%` : "—", cls: wr >= 50 ? "text-emerald-400" : "text-rose-400" },
    { label: "Expected", value: data ? `${data.summary.expected_wr.toFixed(1)}%` : "—", cls: "text-zinc-200" },
    { label: "Odds-Ratio Δ", value: data ? `${delta >= 0 ? "+" : ""}${delta.toFixed(2)}%` : "—", cls: delta >= 0 ? "text-emerald-400" : "text-rose-400" },
    { label: "Games", value: data ? data.summary.games.toLocaleString() : "—", cls: "text-white" },
  ];
  return (
    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center w-full lg:w-auto">
      {cards.map((c) => (
        <div key={c.label} className="rounded-xl bg-[#07090e]/80 backdrop-blur-sm border border-white/[0.07] px-4 py-3 min-w-[104px]">
          <div className="text-[10px] uppercase tracking-wider text-zinc-500">{c.label}</div>
          <div className={`text-xl font-mono tabular-nums font-semibold mt-1 ${c.cls}`}>{c.value}</div>
        </div>
      ))}
    </div>
  );
}

function useMatchupData(champA: number, champB: number, q: string) {
  const [retryTick, setRetryTick] = useState(0);
  const key = `${champA}:${champB}:${q}`;
  const [req, setReq] = useState<{ key: string; state: AsyncState<MatchupResponse> }>({
    key: "",
    state: { status: "loading" },
  });
  useEffect(() => {
    let active = true;
    apiFetch<MatchupResponse>(`/api/v1/matchups/${champA}/${champB}${q}`)
      .then((data) => {
        if (active) setReq({ key, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active) setReq({ key, state: { status: "error", error: err instanceof Error ? err.message : "Failed to load matchup" } });
      });
    return () => {
      active = false;
    };
  }, [champA, champB, q, key, retryTick]);
  return {
    data: req.state.status === "ready" ? req.state.data : null,
    error: req.key === key && req.state.status === "error" ? req.state.error : null,
    loading: req.key !== key || req.state.status === "loading",
    retry: () => {
      setReq({ key: "", state: { status: "loading" } });
      setRetryTick((t) => t + 1);
    },
  };
}

function buildCombinedScaling(data: MatchupResponse | null) {
  if (!data) return [];
  const mapA = new Map<number, number>();
  const mapB = new Map<number, number>();
  for (const pt of data.scaling_a.points) {
    mapA.set(pt.minute, pt.power_per_min ?? pt.causal_lift);
  }
  for (const pt of data.scaling_b.points) {
    mapB.set(pt.minute, pt.power_per_min ?? pt.causal_lift);
  }
  const minutes = Array.from(new Set([...mapA.keys(), ...mapB.keys()])).sort((x, y) => x - y);
  return minutes.map((minute) => ({
    minute,
    a: mapA.get(minute) ?? 0,
    b: mapB.get(minute) ?? 0,
  }));
}

function buildMatchupUrl(nextA: number, nextB: number, roleA: string, roleB: string): string {
  const qs = new URLSearchParams();
  if (roleA) qs.set("roleA", roleA);
  if (roleB) qs.set("roleB", roleB);
  const suffix = qs.toString();
  return `/matchups/${nextA}/${nextB}${suffix ? `?${suffix}` : ""}`;
}

function resolveMatchupRole(paramRole: string | null, roster: ChampionMetaRow[], champId: number): string {
  if (paramRole) return paramRole;
  return roster.find((c) => c.champion_id === champId)?.role ?? "";
}

export default function MatchupPage() {
  const params = useParams<{ champA: string; champB: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const champA = Number(params.champA);
  const champB = Number(params.champB);
  const { filters } = useFilters();
  const [roster, setRoster] = useState<ChampionMetaRow[]>([]);

  const q = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
  });

  useEffect(() => {
    let active = true;
    apiFetch<{ champions: ChampionMetaRow[] }>(`/api/v1/meta${q}`)
      .then((res) => {
        if (active) setRoster(res.champions);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [q]);

  const roleA = resolveMatchupRole(searchParams.get("roleA"), roster, champA);
  const roleB = resolveMatchupRole(searchParams.get("roleB"), roster, champB);
  const matchupQuery = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
    role_a: roleA || undefined,
    role_b: roleB || undefined,
  });

  const { data, error, loading, retry } = useMatchupData(champA, champB, matchupQuery);

  const allPickerChampions = useMemo(
    () => roster.map((c) => ({ champion_id: c.champion_id, name: c.name, icon_url: c.icon_url })),
    [roster]
  );

  const navigateMatchup = (nextA: number, nextB: number, nextRoleA: string, nextRoleB: string) => {
    router.push(buildMatchupUrl(nextA, nextB, nextRoleA, nextRoleB));
  };

  const handleSelectRoleA = (nextRole: string) => {
    navigateMatchup(champA, champB, nextRole, !roleB || roleB === roleA ? nextRole : roleB);
  };

  const handleSelectRoleB = (nextRole: string) => {
    navigateMatchup(champA, champB, roleA, nextRole);
  };

  const combinedScaling = buildCombinedScaling(data);

  return (
    <div className="min-h-screen bg-[#07090e]">
      <FilterBar showRole={false} />
      <main className="max-w-[1380px] mx-auto px-5 sm:px-8 py-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-2xl font-semibold tracking-tight text-white">
                Head-to-Head Matchup
              </h1>
              {loading && data !== null && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-2.5 py-0.5 text-[11px] font-medium text-zinc-300">
                  <Loader2 className="h-3 w-3 animate-spin text-emerald-400" />
                  Updating…
                </span>
              )}
            </div>
            <p className="text-[13px] text-zinc-400 mt-1">
              Odds-ratio expected win rate vs actual regularized outcome
            </p>
          </div>
        </div>

        {/* Dual-Splash Dark Hero Banner (overflow-hidden isolated to background layer so ChampionPicker never clips) */}
        <section className="surface-card relative">
          <SplashBackdrop keyA={data?.champ_a.key} keyB={data?.champ_b.key} />

          <div className="relative p-6 sm:p-7 flex flex-col lg:flex-row items-center justify-between gap-6">
            <MatchupSideControls
              side="A"
              champ={data?.champ_a}
              scalingArchetype={data?.scaling_a.archetype}
              role={roleA}
              onRoleChange={handleSelectRoleA}
              champions={allPickerChampions}
              allChampions={allPickerChampions}
              value={champA}
              excludeId={champB}
              onSelectChampion={(id) => navigateMatchup(id, champB, roleA, roleB)}
            />
            <MatchupSummaryStrip data={data} />
            <MatchupSideControls
              side="B"
              champ={data?.champ_b}
              scalingArchetype={data?.scaling_b.archetype}
              role={roleB}
              onRoleChange={handleSelectRoleB}
              champions={allPickerChampions}
              allChampions={allPickerChampions}
              value={champB}
              excludeId={champA}
              onSelectChampion={(id) => navigateMatchup(champA, id, roleA, roleB)}
            />
          </div>
        </section>

        {loading || !data ? (
          error !== null && !loading ? (
            <div className="surface-card py-20 px-6 text-center space-y-3">
              <div className="text-sm text-rose-300">Failed to load matchup analysis: {error}</div>
              <button
                type="button"
                onClick={retry}
                className="rounded-lg bg-white/[0.06] px-3.5 py-1.5 text-xs font-medium text-zinc-200 ring-1 ring-white/[0.1] hover:bg-white/[0.1] transition-colors cursor-pointer"
              >
                Retry
              </button>
            </div>
          ) : (
            <div className="py-20 text-center text-zinc-500 text-sm">
              Loading matchup analysis…
            </div>
          )
        ) : (
          <>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <section className="surface-card p-6">
                <h2 className="text-[15px] font-semibold text-white">
                  Power Curve Comparison (ΔWP / min)
                </h2>
                <p className="text-xs text-zinc-500 mt-0.5 mb-4">
                  <span className="text-emerald-300">{data.champ_a.name}</span> vs{" "}
                  <span className="text-rose-300">{data.champ_b.name}</span>
                </p>
                <div className="h-[260px] w-full">
                  <ResponsiveContainer width="100%" height={260}>
                    <LineChart
                      data={combinedScaling}
                      margin={{ top: 10, right: 12, left: -12, bottom: 0 }}
                    >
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
                      <ReferenceLine y={0} stroke="rgba(255,255,255,0.22)" />
                      <Line
                        type="monotone"
                        dataKey="a"
                        name={data.champ_a.name}
                        stroke="#34d399"
                        strokeWidth={2.2}
                        dot={false}
                      />
                      <Line
                        type="monotone"
                        dataKey="b"
                        name={data.champ_b.name}
                        stroke="#fb7185"
                        strokeWidth={2.2}
                        dot={false}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </section>

              <section className="surface-card p-6">
                <h2 className="text-[15px] font-semibold text-white">
                  Win Rate by Rank Tier
                </h2>
                <p className="text-xs text-zinc-500 mt-0.5 mb-4">
                  {data.champ_a.name} vs {data.champ_b.name}
                </p>
                <div className="h-[260px] w-full">
                  <ResponsiveContainer width="100%" height={260}>
                    <BarChart
                      data={data.tier_breakdown}
                      margin={{ top: 10, right: 12, left: -12, bottom: 0 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
                      <XAxis
                        dataKey="tier"
                        stroke="#71717a"
                        fontSize={10}
                        interval={0}
                        tickFormatter={(t: string) => TIER_SHORT[t] || t}
                      />
                      <YAxis
                        domain={[0, 100]}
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
                        name="WR %"
                        fill="#818cf8"
                        radius={[6, 6, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </section>
            </div>

            <ItemWPATable
              slots={data.item_slots}
              context="all"
              onContextChange={() => {}}
              showContextBar={false}
              title={`${data.champ_a.name} Item WPA vs ${data.champ_b.name}`}
              subtitle="Matchup-specific item win probability added across slots."
            />
          </>
        )}
      </main>
    </div>
  );
}
