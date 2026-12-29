"use client";

import { useEffect, useMemo, useState } from "react";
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
import { apiFetch, AsyncState, buildQuery, ChampionDetailResponse, ItemSlotRow, PairRow, RoleDistributionRow } from "@/lib/api";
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
                      {r.win_rate.toFixed(1)}% WR{r.expected_wr !== undefined ? ` (exp ${r.expected_wr.toFixed(1)}%)` : ""}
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

function toggleSlotSelection(
  prev: { champId: number; items: Record<number, number> },
  champId: number,
  slotIndex: number,
  itemId: number
) {
  const base = prev.champId === champId ? prev.items : {};
  const next = { ...base };
  if (base[slotIndex] === itemId) delete next[slotIndex];
  else next[slotIndex] = itemId;
  return { champId, items: next };
}

interface CurveDatum {
  x: number;
  y: number;
  avg_level?: number;
}

function buildPowerCurveConfig(
  data: ChampionDetailResponse,
  mode: "minute" | "level",
  showRawScaling: boolean
): { rows: CurveDatum[]; label: string; isLevel: boolean } {
  const levelPoints = data.scaling.level_points ?? [];
  if (mode === "level" && levelPoints.length >= 3) {
    return {
      rows: levelPoints.map((p) => ({ x: p.level, y: p.power_per_min })),
      label: "Advantage Gained / min (%)",
      isLevel: true,
    };
  }
  if (showRawScaling) {
    return {
      rows: data.scaling.points
        .filter((p) => p.raw_length_delta !== null)
        .map((p) => ({ x: p.minute, y: p.raw_length_delta ?? 0, avg_level: p.avg_level })),
      label: "Win Rate vs 50% (by Game Length)",
      isLevel: false,
    };
  }
  return {
    rows: data.scaling.points.map((p) => ({ x: p.minute, y: p.power_per_min, avg_level: p.avg_level })),
    label: "Advantage Gained / min (%)",
    isLevel: false,
  };
}

function PowerCurveCard({
  data,
  showRawScaling,
  setShowRawScaling,
}: {
  data: ChampionDetailResponse;
  showRawScaling: boolean;
  setShowRawScaling: (fn: (v: boolean) => boolean) => void;
}) {
  const [xAxisMode, setXAxisMode] = useState<"minute" | "level">("minute");
  const hasLevels = (data.scaling.level_points?.length ?? 0) >= 3;
  const { rows, label, isLevel } = buildPowerCurveConfig(data, xAxisMode, showRawScaling);
  const strokeColor = showRawScaling ? "#818cf8" : "#34d399";

  return (
    <section className="surface-card p-6">
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h2 className="text-[15px] font-semibold text-white">Power Over the Game</h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            {showRawScaling
              ? "Simple win rate minus 50% by game length"
              : "How fast this champion gains or loses win chance vs an average champ in their role"}
            {" · "}
            <span className="text-zinc-200">{formatScalingLabel(data.scaling.archetype)}</span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          {hasLevels && !showRawScaling && (
            <div className="inline-flex rounded-lg bg-[#07090e] ring-1 ring-white/[0.08] p-0.5 text-xs">
              {(["minute", "level"] as const).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setXAxisMode(m)}
                  className={`px-2 py-1 rounded-md transition-all cursor-pointer ${
                    xAxisMode === m ? "bg-[#141824] text-white" : "text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  {m === "minute" ? "By Min" : "By Level"}
                </button>
              ))}
            </div>
          )}
          <button
            type="button"
            onClick={() => setShowRawScaling((v) => !v)}
            className={`text-xs px-2.5 py-1.5 rounded-lg ring-1 transition-all cursor-pointer ${
              showRawScaling
                ? "ring-indigo-400/40 bg-indigo-400/10 text-indigo-300"
                : "ring-white/[0.08] text-zinc-400 hover:text-zinc-100"
            }`}
          >
            {showRawScaling ? "Show Power Gain" : "WR by Length"}
          </button>
        </div>
      </div>
      <div className="h-[260px] w-full">
        <ResponsiveContainer width="100%" height={260}>
          <AreaChart data={rows} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
            <defs>
              <linearGradient id="powerCurveGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor={strokeColor} stopOpacity={0.28} />
                <stop offset="95%" stopColor={strokeColor} stopOpacity={0.01} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
            <XAxis dataKey="x" stroke="#71717a" fontSize={11} tickFormatter={(v) => (isLevel ? `Lv ${v}` : `${v}m`)} />
            <YAxis stroke="#71717a" fontSize={11} tickFormatter={(v) => `${v > 0 ? "+" : ""}${v}%`} />
            <Tooltip
              contentStyle={{ backgroundColor: "#141824", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 10, fontSize: 12 }}
              labelFormatter={(val, payload) => {
                if (isLevel) return `Level ${val}`;
                const row = payload?.[0]?.payload as CurveDatum | undefined;
                return row?.avg_level ? `Minute ${val} · Avg Lv ${row.avg_level}` : `Minute ${val}`;
              }}
            />
            <ReferenceLine y={0} stroke="rgba(255,255,255,0.22)" label={{ value: "Even (0%)", position: "insideTopRight", fill: "#71717a", fontSize: 10 }} />
            <Area type="monotone" dataKey="y" name={label} stroke={strokeColor} fill="url(#powerCurveGrad)" strokeWidth={2.2} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function RoleSensitivityCard({
  data,
  roleSpreadData,
  rightTab,
  setRightTab,
}: {
  data: ChampionDetailResponse;
  roleSpreadData: { role: string; sigma: number }[];
  rightTab: "spread" | "mastery";
  setRightTab: (t: "spread" | "mastery") => void;
}) {
  const isSpread = rightTab === "spread";
  const m = data.mastery;
  const masterySub =
    m.floor_wr !== null && m.ceiling_wr !== null && m.mastery_delta !== null
      ? `Low exp ${m.floor_wr.toFixed(1)}% → High exp ${m.ceiling_wr.toFixed(1)}% (${m.mastery_delta >= 0 ? "+" : ""}${m.mastery_delta.toFixed(1)}%)`
      : "More games needed to measure mastery gain";
  return (
    <section className="surface-card p-6">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <h2 className="text-[15px] font-semibold text-white">
            {isSpread ? "Which Enemy Roles Swing Games Most" : "Win Rate by Mastery / Experience"}
          </h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            {isSpread ? "Bigger bar = that enemy role creates tougher counters" : masterySub}
          </p>
        </div>
        <div className="inline-flex rounded-lg bg-[#07090e] ring-1 ring-white/[0.08] p-0.5 text-xs shrink-0">
          {(["spread", "mastery"] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setRightTab(tab)}
              className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${
                rightTab === tab ? "bg-[#141824] text-white" : "text-zinc-400 hover:text-zinc-200"
              }`}
            >
              {tab === "spread" ? "By Role" : "Mastery"}
            </button>
          ))}
        </div>
      </div>
      <div className="h-[260px] w-full">
        <ResponsiveContainer width="100%" height={260}>
          {isSpread ? (
            <BarChart data={roleSpreadData} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
              <XAxis dataKey="role" stroke="#71717a" fontSize={11} />
              <YAxis stroke="#71717a" fontSize={11} tickFormatter={(v) => `${v}%`} domain={[0, (dataMax: number) => Math.max(0.5, Math.ceil(dataMax * 1.25 * 2) / 2)]} />
              <Tooltip contentStyle={{ backgroundColor: "#141824", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 10, fontSize: 12 }} />
              <Bar dataKey="sigma" name="True Spread σ (%)" fill="#818cf8" radius={[6, 6, 0, 0]} />
            </BarChart>
          ) : (
            <BarChart data={data.mastery.buckets} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
              <XAxis dataKey="bucket" stroke="#71717a" fontSize={11} />
              <YAxis domain={[40, 62]} stroke="#71717a" fontSize={11} tickFormatter={(v) => `${v}%`} />
              <Tooltip contentStyle={{ backgroundColor: "#141824", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 10, fontSize: 12 }} />
              <ReferenceLine y={50} stroke="rgba(255,255,255,0.22)" />
              <Bar dataKey="win_rate" name="Win Rate %" fill="#a78bfa" radius={[6, 6, 0, 0]} />
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function RuneRowList({ title, rows }: { title: string; rows: { id: number; name: string; icon_url?: string; pick_rate: number; wpa: number }[] }) {
  return (
    <div>
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mb-3">{title}</h3>
      <div className="space-y-2">
        {rows.map((r) => (
          <div key={r.id} className="flex items-center justify-between gap-3 rounded-xl bg-[#07090e] border border-white/[0.07] px-3.5 py-2 text-xs">
            <span className="flex items-center gap-2 min-w-0">
              {r.icon_url ? (
                <img src={r.icon_url} alt={r.name} className="w-5 h-5 rounded-full object-contain bg-white/[0.04] shrink-0" />
              ) : null}
              <span className="text-zinc-100 font-medium truncate">{r.name}</span>
            </span>
            <div className="flex items-center gap-3 shrink-0 font-mono tabular-nums">
              <span className={`font-semibold ${deltaColor(r.wpa)}`}>{r.wpa >= 0 ? "+" : ""}{r.wpa.toFixed(2)}%</span>
              <span className="text-zinc-500 w-11 text-right">{r.pick_rate.toFixed(1)}%</span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function RunesSection({ data }: { data: ChampionDetailResponse }) {
  const primaries = data.runes.primary_minors ?? [];
  const secondaries = data.runes.secondary_minors ?? [];
  const shards = data.runes.stat_shards ?? [];
  const hasMinors = primaries.length > 0 || secondaries.length > 0 || shards.length > 0;
  return (
    <section className="surface-card p-6 space-y-5">
      <div className="pb-4 border-b border-white/[0.07]">
        <h2 className="text-[15px] font-semibold text-white">Runes &amp; Stat Shards</h2>
        <p className="text-xs text-zinc-500 mt-0.5">
          Win-rate difference vs this champion&apos;s baseline across keystones, minor runes, and stat shards.
        </p>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <RuneRowList title="Keystones" rows={data.runes.keystones} />
        <RuneRowList title="Secondary Trees" rows={data.runes.secondary_trees} />
      </div>
      {hasMinors && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5 pt-4 border-t border-white/[0.06]">
          {primaries.map((g) => (
            <RuneRowList key={g.label} title={`Primary ${g.label}`} rows={g.items} />
          ))}
          {secondaries.length > 0 && <RuneRowList title="Secondary Minor Runes" rows={secondaries} />}
          {shards.map((g) => (
            <RuneRowList key={g.label} title={`Shard · ${g.label}`} rows={g.items} />
          ))}
        </div>
      )}
    </section>
  );
}

function RoleSelectorBar({
  roles,
  activeRole,
  onSelectRole,
}: {
  roles: RoleDistributionRow[];
  activeRole: string;
  onSelectRole: (role: string) => void;
}) {
  const active = (activeRole || "ALL").toUpperCase();
  const activeCls = "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/35";
  const idleCls = "bg-white/[0.04] text-zinc-300 ring-1 ring-white/[0.08] hover:bg-white/[0.08] hover:text-white";
  return (
    <div className="flex flex-wrap items-center gap-1.5 mt-2.5 text-xs">
      <button
        type="button"
        onClick={() => onSelectRole("ALL")}
        className={`relative overflow-hidden px-2.5 py-1 rounded-md font-medium transition-colors cursor-pointer ${
          active === "ALL" ? activeCls : idleCls
        }`}
      >
        All
      </button>
      {roles.map((r) => {
        const isActive = active === r.role.toUpperCase();
        const label = formatRole(r.role);
        return (
          <button
            key={r.role}
            type="button"
            title={`${label}: ${r.games.toLocaleString()} games · ${r.win_rate.toFixed(1)}% WR`}
            onClick={() => onSelectRole(r.role)}
            className={`relative overflow-hidden px-2.5 py-1 rounded-md font-medium transition-colors cursor-pointer ${
              isActive ? activeCls : idleCls
            }`}
          >
            <span>{label}</span>
            <span className={`ml-1.5 font-mono tabular-nums ${isActive ? "text-emerald-200/90" : "text-zinc-400"}`}>
              {r.pick_share.toFixed(1)}%
            </span>
            <span
              aria-hidden="true"
              className={`absolute bottom-0 left-0 h-[2px] ${isActive ? "bg-emerald-400" : "bg-white/25"}`}
              style={{ width: `${Math.min(100, Math.max(4, r.pick_share))}%` }}
            />
          </button>
        );
      })}
    </div>
  );
}

function ChampionHero({
  data,
  activeRole,
  onSelectRole,
}: {
  data: ChampionDetailResponse;
  activeRole: string;
  onSelectRole: (role: string) => void;
}) {
  const c = data.champion;
  const kpis: { label: string; value: string; cls: string; title?: string }[] = [
    { label: "Win Rate", value: `${c.win_rate.toFixed(2)}%`, cls: c.win_rate >= 50 ? "text-emerald-400" : "text-rose-400" },
    {
      label: "Safe Blind Pick",
      value: c.blindability === null ? "—" : `${c.blindability.toFixed(0)}`,
      cls: c.blindability === null ? "text-zinc-500" : c.blindability >= 60 ? "text-emerald-400" : c.blindability <= 30 ? "text-amber-300" : "text-zinc-100",
      title: "Chance you avoid facing a strong counter in any enemy role (shows — until enough games are collected)",
    },
    {
      label: "Matchup Swing",
      value: c.true_spread_pct === null ? "—" : `${c.true_spread_pct.toFixed(2)}%`,
      cls: c.true_spread_pct === null ? "text-zinc-500" : "text-white",
      title: "How much win rate swings across matchups (lower = more consistent)",
    },
    {
      label: "Team Fit",
      value: c.centrality.toFixed(0),
      cls: "text-indigo-300",
      title: "How many strong team comps this champion fits into (0–100)",
    },
    {
      label: "Mastery Gain",
      value: c.mastery_delta === null ? "—" : `${c.mastery_delta >= 0 ? "+" : ""}${c.mastery_delta.toFixed(1)}%`,
      cls: c.mastery_delta === null ? "text-zinc-500" : c.mastery_delta >= 0 ? "text-emerald-300" : "text-rose-300",
    },
  ];
  return (
    <section className="surface-card relative overflow-hidden">
      {c.key && (
        <img
          src={`https://ddragon.leagueoflegends.com/cdn/img/champion/splash/${c.key}_0.jpg`}
          alt=""
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 w-full h-full object-cover object-[50%_22%] opacity-25"
        />
      )}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#0e1118] via-[#0e1118]/90 to-[#0e1118]/50" />
      <div className="relative p-6 sm:p-7 flex flex-col xl:flex-row xl:items-center justify-between gap-6">
        <div className="flex items-center gap-5">
          {c.icon_url ? (
            <img src={c.icon_url} alt={c.name} className="w-[72px] h-[72px] rounded-2xl ring-1 ring-white/15 shadow-xl object-cover bg-[#141824] shrink-0" />
          ) : (
            <div className="w-[72px] h-[72px] rounded-2xl ring-1 ring-white/15 bg-[#141824] flex items-center justify-center text-lg font-semibold text-zinc-300 shrink-0">
              {c.name.slice(0, 2)}
            </div>
          )}
          <div>
            <h1 className="text-3xl font-semibold tracking-tight text-white">{c.name}</h1>
            <RoleSelectorBar
              roles={data.role_distribution ?? []}
              activeRole={activeRole}
              onSelectRole={onSelectRole}
            />
            <div className="flex flex-wrap items-center gap-2 mt-2 text-xs">
              <span className="px-2.5 py-0.5 rounded-md bg-emerald-500/10 text-emerald-300 ring-1 ring-emerald-500/20">
                Scaling: {formatScalingLabel(c.scaling_archetype)}
              </span>
              <span className="text-zinc-400 font-mono tabular-nums ml-1">{c.games.toLocaleString()} games</span>
            </div>
          </div>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          {kpis.map((kpi) => (
            <div key={kpi.label} title={kpi.title} className="rounded-xl bg-[#07090e]/75 backdrop-blur-sm border border-white/[0.07] px-4 py-3 text-right min-w-[112px]">
              <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-500 whitespace-nowrap">
                {kpi.label === "True Spread σ" ? <>True Spread <span className="normal-case">σ</span></> : kpi.label}
              </div>
              <div className={`text-lg font-mono tabular-nums font-semibold mt-1 ${kpi.cls}`}>{kpi.value}</div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function useChampionData(champId: number, q: string) {
  const [req, setReq] = useState<{ key: string; state: AsyncState<ChampionDetailResponse> }>({
    key: "",
    state: { status: "loading" },
  });
  useEffect(() => {
    if (!champId) return;
    let active = true;
    apiFetch<ChampionDetailResponse>(`/api/v1/champions/${champId}${q}`)
      .then((data) => {
        if (active) setReq({ key: q, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active) setReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed" } });
      });
    return () => {
      active = false;
    };
  }, [champId, q]);
  return {
    data: req.state.status === "ready" ? req.state.data : null,
    loading: Boolean(champId) && (req.key !== q || req.state.status === "loading"),
  };
}

function useScopedItems(champId: number, q: string, enabled: boolean) {
  const [req, setReq] = useState<{ key: string; state: AsyncState<ChampionItemsResponse> }>({
    key: "",
    state: { status: "loading" },
  });
  useEffect(() => {
    if (!champId || !enabled) return;
    let active = true;
    apiFetch<ChampionItemsResponse>(`/api/v1/champions/${champId}/items${q}`)
      .then((data) => {
        if (active) setReq({ key: q, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active) setReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed" } });
      });
    return () => {
      active = false;
    };
  }, [champId, q, enabled]);
  return {
    override: enabled && req.state.status === "ready" ? req.state.data : null,
    loading: enabled && (req.key !== q || req.state.status === "loading"),
  };
}

function resolveConditionedMatches(
  selectedParam: string,
  override: ChampionItemsResponse | null
): number | null {
  if (!selectedParam || !override) return null;
  return override.conditioned_matches ?? override.total_matches ?? null;
}

export default function ChampionDetailPage() {
  const params = useParams<{ id: string }>();
  const champId = Number(params.id);
  const { filters, setFilters } = useFilters();
  const [context, setContext] = useState("all");
  const [selectionState, setSelectionState] = useState<{ champId: number; items: Record<number, number> }>({
    champId,
    items: {},
  });
  const selectedItems = useMemo(
    () => (selectionState.champId === champId ? selectionState.items : {}),
    [selectionState, champId]
  );
  const [showRawScaling, setShowRawScaling] = useState(false);
  const [rightTab, setRightTab] = useState<"spread" | "mastery">("spread");

  const filterParams = {
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
    role: filters.role,
  };
  const baseQuery = buildQuery(filterParams);
  const selectedParam = useMemo(
    () => Object.entries(selectedItems).sort(([a], [b]) => Number(a) - Number(b)).map(([s, id]) => `${s}:${id}`).join(","),
    [selectedItems]
  );
  const itemsOverrideActive = context !== "all" || Boolean(selectedParam);
  const itemsQuery = buildQuery({ ...filterParams, context, selected: selectedParam || undefined });

  const { data, loading } = useChampionData(champId, baseQuery);
  const { override, loading: itemsLoading } = useScopedItems(champId, itemsQuery, itemsOverrideActive);
  const itemSlots = override?.item_slots ?? data?.item_slots ?? [];
  const conditionedMatches = resolveConditionedMatches(selectedParam, override);

  const handleToggleItem = (slotIndex: number, itemId: number) =>
    setSelectionState((prev) => toggleSlotSelection(prev, champId, slotIndex, itemId));

  const handleClearSelected = () => setSelectionState({ champId, items: {} });

  const roleSpreadData = Object.entries(data?.champion.role_spreads ?? {}).map(([role, sigma]) => ({
    role: role === "SUPPORT" ? "SUP" : role === "JUNGLE" ? "JNG" : role,
    sigma,
  }));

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
            <ChampionHero
              data={data}
              activeRole={filters.role}
              onSelectRole={(role) => {
                setFilters((prev) => ({ ...prev, role }));
                setSelectionState({ champId, items: {} });
              }}
            />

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

            {(data.runes.keystones.length > 0 || data.runes.secondary_trees.length > 0) && (
              <RunesSection data={data} />
            )}

            {/* 2-Column Analytical Row */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <PowerCurveCard
                data={data}
                showRawScaling={showRawScaling}
                setShowRawScaling={setShowRawScaling}
              />

              <RoleSensitivityCard
                data={data}
                roleSpreadData={roleSpreadData}
                rightTab={rightTab}
                setRightTab={setRightTab}
              />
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
