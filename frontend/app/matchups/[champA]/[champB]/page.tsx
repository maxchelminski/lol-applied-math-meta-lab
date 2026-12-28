"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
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
import { apiFetch, buildQuery, ChampionMetaRow, ItemSlotRow, ScalingPoint } from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatScalingLabel } from "@/lib/labels";

const ROLE_PILLS = [
  { value: "TOP", label: "TOP" },
  { value: "JUNGLE", label: "JNG" },
  { value: "MID", label: "MID" },
  { value: "BOT", label: "BOT" },
  { value: "SUPPORT", label: "SUP" },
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

export default function MatchupPage() {
  const params = useParams<{ champA: string; champB: string }>();
  const router = useRouter();
  const champA = Number(params.champA);
  const champB = Number(params.champB);
  const { filters } = useFilters();
  const [roster, setRoster] = useState<ChampionMetaRow[]>([]);
  const [roleA, setRoleA] = useState<string>("");
  const [roleB, setRoleB] = useState<string>("");
  const [data, setData] = useState<MatchupResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const q = buildQuery({
      start_date: filters.startDate,
      end_date: filters.endDate,
      tier: filters.tier,
      region: filters.region,
    });
    apiFetch<{ champions: ChampionMetaRow[] }>(`/api/v1/meta${q}`)
      .then((res) => setRoster(res.champions))
      .catch(() => {});
  }, [filters.startDate, filters.endDate, filters.tier, filters.region]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    const q = buildQuery({
      start_date: filters.startDate,
      end_date: filters.endDate,
      tier: filters.tier,
      region: filters.region,
    });
    apiFetch<MatchupResponse>(`/api/v1/matchups/${champA}/${champB}${q}`)
      .then((res) => {
        if (active) setData(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [champA, champB, filters.startDate, filters.endDate, filters.tier, filters.region]);

  useEffect(() => {
    if (roster.length === 0) return;
    const foundA = roster.find((c) => c.champion_id === champA);
    const foundB = roster.find((c) => c.champion_id === champB);
    if (foundA && !roleA) setRoleA(foundA.role);
    if (foundB && !roleB) setRoleB(foundB.role);
  }, [roster, champA, champB, roleA, roleB]);

  const pickerChampionsA = useMemo(
    () =>
      roster
        .filter((c) => !roleA || c.role === roleA)
        .map((c) => ({
          champion_id: c.champion_id,
          name: c.name,
          icon_url: c.icon_url,
          role: c.role,
        })),
    [roster, roleA]
  );

  const pickerChampionsB = useMemo(
    () =>
      roster
        .filter((c) => !roleB || c.role === roleB)
        .map((c) => ({
          champion_id: c.champion_id,
          name: c.name,
          icon_url: c.icon_url,
          role: c.role,
        })),
    [roster, roleB]
  );

  const handleSelectRoleA = (nextRole: string) => {
    setRoleA(nextRole);
    setRoleB(nextRole);
    const pool = roster.filter((c) => c.role === nextRole);
    if (pool.length === 0) return;

    const currentA = pool.find((c) => c.champion_id === champA);
    const nextA = currentA ? currentA.champion_id : pool[0].champion_id;

    const currentB = pool.find(
      (c) => c.champion_id === champB && c.champion_id !== nextA
    );
    const fallbackB = pool.find((c) => c.champion_id !== nextA) ?? pool[0];
    const nextB = currentB ? currentB.champion_id : fallbackB.champion_id;

    if (nextA !== champA || nextB !== champB) {
      router.push(`/matchups/${nextA}/${nextB}`);
    }
  };

  const handleSelectRoleB = (nextRole: string) => {
    setRoleB(nextRole);
    const pool = roster.filter((c) => c.role === nextRole);
    if (pool.length === 0) return;

    const currentB = pool.find((c) => c.champion_id === champB);
    if (!currentB) {
      const nextB = pool.find((c) => c.champion_id !== champA)?.champion_id ?? pool[0].champion_id;
      if (nextB !== champB) {
        router.push(`/matchups/${champA}/${nextB}`);
      }
    }
  };

  const combinedScaling =
    data?.scaling_a.points.map((pa, idx) => ({
      minute: pa.minute,
      a: pa.power_per_min ?? pa.causal_lift,
      b:
        data.scaling_b.points[idx]?.power_per_min ??
        data.scaling_b.points[idx]?.causal_lift ??
        0,
    })) || [];

  const splashA = data?.champ_a.key
    ? `https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${data.champ_a.key}_0.jpg`
    : undefined;
  const splashB = data?.champ_b.key
    ? `https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${data.champ_b.key}_0.jpg`
    : undefined;

  return (
    <div className="min-h-screen bg-[#07090e]">
      <FilterBar showRole={false} />
      <main className="max-w-[1380px] mx-auto px-5 sm:px-8 py-8 space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">
              Head-to-Head Matchup
            </h1>
            <p className="text-[13px] text-zinc-400 mt-1">
              Odds-ratio expected win rate vs actual regularized outcome
            </p>
          </div>
        </div>

        {/* Dual-Splash Dark Hero Banner (overflow-hidden isolated to background layer so ChampionPicker never clips) */}
        <section className="surface-card relative">
          <div className="pointer-events-none absolute inset-0 overflow-hidden rounded-[14px] grid grid-cols-2">
            <div className="relative overflow-hidden">
              {splashA && (
                <img
                  src={splashA}
                  alt=""
                  aria-hidden="true"
                  className="w-full h-full object-cover object-[50%_20%] opacity-25"
                />
              )}
              <div className="absolute inset-0 bg-gradient-to-r from-[#0e1118]/40 via-[#0e1118]/80 to-[#0e1118]" />
            </div>
            <div className="relative overflow-hidden">
              {splashB && (
                <img
                  src={splashB}
                  alt=""
                  aria-hidden="true"
                  className="w-full h-full object-cover object-[50%_20%] opacity-25"
                />
              )}
              <div className="absolute inset-0 bg-gradient-to-l from-[#0e1118]/40 via-[#0e1118]/80 to-[#0e1118]" />
            </div>
          </div>

          <div className="relative p-6 sm:p-7 flex flex-col lg:flex-row items-center justify-between gap-6">
            {/* Side A */}
            <div className="flex flex-col items-center lg:items-start gap-3 w-full lg:w-[270px]">
              <div className="flex items-center gap-3.5">
                {data?.champ_a.icon_url ? (
                  <img
                    src={data.champ_a.icon_url}
                    alt={data.champ_a.name}
                    className="w-16 h-16 rounded-2xl ring-1 ring-emerald-400/30 bg-[#141824] object-cover shrink-0"
                  />
                ) : (
                  <div className="w-16 h-16 rounded-2xl ring-1 ring-white/10 bg-[#141824] shrink-0" />
                )}
                <div>
                  <div className="text-xl font-semibold text-white">
                    {data?.champ_a.name ?? "Champion A"}
                  </div>
                  <div className="text-xs text-emerald-300 mt-0.5">
                    {data ? formatScalingLabel(data.scaling_a.archetype) : "—"}
                  </div>
                </div>
              </div>
              <div className="inline-flex w-full rounded-lg bg-[#07090e]/85 border border-white/[0.07] p-0.5">
                {ROLE_PILLS.map((r) => (
                  <button
                    key={r.value}
                    type="button"
                    onClick={() => handleSelectRoleA(r.value)}
                    className={`flex-1 py-1 rounded-md text-[10px] font-medium tracking-wide transition-all cursor-pointer ${
                      roleA === r.value
                        ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-400/30"
                        : "text-zinc-500 hover:text-zinc-200"
                    }`}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
              <ChampionPicker
                champions={pickerChampionsA}
                value={champA}
                excludeIds={[champB]}
                onSelect={(id) => router.push(`/matchups/${id}/${champB}`)}
                placeholder="Select champion A…"
                className="w-full"
              />
            </div>

            {/* Center Stats Strip */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center w-full lg:w-auto">
              <div className="rounded-xl bg-[#07090e]/80 backdrop-blur-sm border border-white/[0.07] px-4 py-3 min-w-[104px]">
                <div className="text-[10px] uppercase tracking-wider text-zinc-500">
                  Actual WR
                </div>
                <div
                  className={`text-xl font-mono tabular-nums font-semibold mt-1 ${
                    (data?.summary.win_rate ?? 50) >= 50
                      ? "text-emerald-400"
                      : "text-rose-400"
                  }`}
                >
                  {data ? `${data.summary.win_rate.toFixed(1)}%` : "—"}
                </div>
              </div>
              <div className="rounded-xl bg-[#07090e]/80 backdrop-blur-sm border border-white/[0.07] px-4 py-3 min-w-[104px]">
                <div className="text-[10px] uppercase tracking-wider text-zinc-500">
                  Expected
                </div>
                <div className="text-xl font-mono tabular-nums font-semibold text-zinc-200 mt-1">
                  {data ? `${data.summary.expected_wr.toFixed(1)}%` : "—"}
                </div>
              </div>
              <div className="rounded-xl bg-[#07090e]/80 backdrop-blur-sm border border-white/[0.07] px-4 py-3 min-w-[104px]">
                <div className="text-[10px] uppercase tracking-wider text-zinc-500">
                  Odds-Ratio Δ
                </div>
                <div
                  className={`text-xl font-mono tabular-nums font-semibold mt-1 ${
                    (data?.summary.shrunk_delta ?? 0) >= 0
                      ? "text-emerald-400"
                      : "text-rose-400"
                  }`}
                >
                  {data
                    ? `${data.summary.shrunk_delta >= 0 ? "+" : ""}${data.summary.shrunk_delta.toFixed(2)}%`
                    : "—"}
                </div>
              </div>
              <div className="rounded-xl bg-[#07090e]/80 backdrop-blur-sm border border-white/[0.07] px-4 py-3 min-w-[104px]">
                <div className="text-[10px] uppercase tracking-wider text-zinc-500">
                  Games
                </div>
                <div className="text-xl font-mono tabular-nums font-semibold text-white mt-1">
                  {data ? data.summary.games.toLocaleString() : "—"}
                </div>
              </div>
            </div>

            {/* Side B */}
            <div className="flex flex-col items-center lg:items-end gap-3 w-full lg:w-[270px]">
              <div className="flex items-center gap-3.5">
                <div className="text-right">
                  <div className="text-xl font-semibold text-white">
                    {data?.champ_b.name ?? "Champion B"}
                  </div>
                  <div className="text-xs text-rose-300 mt-0.5">
                    {data ? formatScalingLabel(data.scaling_b.archetype) : "—"}
                  </div>
                </div>
                {data?.champ_b.icon_url ? (
                  <img
                    src={data.champ_b.icon_url}
                    alt={data.champ_b.name}
                    className="w-16 h-16 rounded-2xl ring-1 ring-rose-400/30 bg-[#141824] object-cover shrink-0"
                  />
                ) : (
                  <div className="w-16 h-16 rounded-2xl ring-1 ring-white/10 bg-[#141824] shrink-0" />
                )}
              </div>
              <div className="inline-flex w-full rounded-lg bg-[#07090e]/85 border border-white/[0.07] p-0.5">
                {ROLE_PILLS.map((r) => (
                  <button
                    key={r.value}
                    type="button"
                    onClick={() => handleSelectRoleB(r.value)}
                    className={`flex-1 py-1 rounded-md text-[10px] font-medium tracking-wide transition-all cursor-pointer ${
                      roleB === r.value
                        ? "bg-rose-500/20 text-rose-300 ring-1 ring-rose-400/30"
                        : "text-zinc-500 hover:text-zinc-200"
                    }`}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
              <ChampionPicker
                champions={pickerChampionsB}
                value={champB}
                excludeIds={[champA]}
                onSelect={(id) => router.push(`/matchups/${champA}/${id}`)}
                placeholder="Select champion B…"
                className="w-full"
              />
            </div>
          </div>
        </section>

        {loading || !data ? (
          <div className="py-20 text-center text-zinc-500 text-sm">
            Loading matchup analysis…
          </div>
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
