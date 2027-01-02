"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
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
import { ArrowLeft, Info, Loader2 } from "lucide-react";
import { FilterBar } from "@/components/FilterBar";
import { ItemWPATable } from "@/components/ItemWPATable";
import { OfflaneCountersTable } from "@/components/OfflaneCountersTable";
import { RoleIcon } from "@/components/RoleIcon";
import { RuneTreePanel } from "@/components/RuneTreePanel";
import { ChampionDetailSkeleton } from "@/components/Skeletons";
import {
  apiFetch,
  AsyncState,
  buildQuery,
  cancelPrefetch,
  ChampionDetailResponse,
  ItemSlotRow,
  PairRow,
  readSessionCache,
  RoleDistributionRow,
  schedulePrefetch,
} from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatBlindPickTier, formatRole, formatScalingLabel, formatTeamFitTier, ROLE_LIST } from "@/lib/labels";

function deltaColor(v: number): string {
  if (v >= 0.9) return "text-emerald-400";
  if (v > 0) return "text-emerald-300/90";
  if (v <= -0.9) return "text-rose-400";
  if (v < 0) return "text-rose-300/90";
  return "text-zinc-400";
}

function buildPairLink(
  champId: number,
  partner: PairRow,
  myRole: string,
  linkMatchup: boolean
): { href: string; prefetchPath: string } {
  if (linkMatchup) {
    const roleQs = myRole !== "ALL" ? `?roleA=${encodeURIComponent(myRole)}&roleB=${encodeURIComponent(myRole)}` : "";
    const apiQs = myRole !== "ALL" ? `?role_a=${encodeURIComponent(myRole)}&role_b=${encodeURIComponent(myRole)}` : "";
    return {
      href: `/matchups/${champId}/${partner.champion_id}${roleQs}`,
      prefetchPath: `/api/v1/matchups/${champId}/${partner.champion_id}${apiQs}`,
    };
  }
  const targetRole = partner.role || "PRIMARY";
  return {
    href: partner.role ? `/champions/${partner.champion_id}?role=${encodeURIComponent(partner.role)}` : `/champions/${partner.champion_id}`,
    prefetchPath: `/api/v1/champions/${partner.champion_id}?role=${encodeURIComponent(targetRole)}`,
  };
}

function formatSignedPct(val: number): string {
  return `${val >= 0 ? "+" : ""}${val.toFixed(2)}%`;
}

function DeltaInfoTip() {
  return (
    <div className="relative group/tip shrink-0">
      <button
        type="button"
        aria-label="How confidence-adjusted delta is calculated"
        className="flex h-6 w-6 items-center justify-center rounded-full text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200 focus:outline-none focus:text-zinc-200 transition-colors cursor-help"
      >
        <Info className="h-3.5 w-3.5" />
      </button>
      <div
        role="tooltip"
        className="pointer-events-none invisible opacity-0 group-hover/tip:visible group-hover/tip:opacity-100 group-focus-within/tip:visible group-focus-within/tip:opacity-100 transition-opacity duration-100 absolute right-0 top-full mt-1.5 z-30 w-64 rounded-xl border border-white/[0.12] bg-[#141824]/98 p-3 text-left shadow-2xl shadow-black/75 backdrop-blur-xl"
      >
        <div className="text-[11px] font-semibold text-white">Confidence-Adjusted Delta</div>
        <p className="mt-1 text-[11px] leading-relaxed text-zinc-400">
          Compares actual WR against expected WR from both champions&apos; standalone strengths, then pulls small-sample pairs closer to 0% so lucky streaks don&apos;t outrank proven results. More games = closer to the raw difference.
        </p>
      </div>
    </div>
  );
}

function PairCard({
  title,
  subtitle,
  rows,
  champId,
  myRole,
  linkMatchup,
}: {
  title: string;
  subtitle: string;
  rows: PairRow[];
  champId: number;
  myRole: string;
  linkMatchup?: boolean;
}) {
  const maxAbs = useMemo(
    () => Math.max(1, ...rows.map((r) => Math.abs(r.delta))),
    [rows]
  );

  return (
    <section className="surface-card p-5">
      <div className="flex items-start justify-between gap-2 mb-4">
        <div>
          <h2 className="text-[14px] font-semibold text-white">{title}</h2>
          <p className="text-xs text-zinc-500 mt-0.5">{subtitle}</p>
        </div>
        <DeltaInfoTip />
      </div>
      <div className="space-y-1.5">
        {rows.length === 0 ? (
          <p className="text-xs text-zinc-500 py-10 text-center">
            Not enough games in selected range.
          </p>
        ) : (
          rows.map((r) => {
            const barWidth = Math.min(100, (Math.abs(r.delta) / maxAbs) * 100);
            const positive = r.delta >= 0;
            const { href, prefetchPath } = buildPairLink(champId, r, myRole, Boolean(linkMatchup));
            return (
              <Link
                key={r.champion_id}
                href={href}
                title={`Raw Δ ${formatSignedPct(r.raw_delta)} · Confidence-adjusted ${formatSignedPct(r.delta)} (${r.games.toLocaleString()} games)`}
                onMouseEnter={() => schedulePrefetch(prefetchPath, 100)}
                onMouseLeave={cancelPrefetch}
                onTouchStart={() => schedulePrefetch(prefetchPath, 0)}
                className="block rounded-xl px-2.5 py-2 hover:bg-white/[0.035] transition-colors group"
              >
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    {r.icon_url ? (
                      <img
                        src={r.icon_url}
                        alt={r.name}
                        width={32}
                        height={32}
                        loading="lazy"
                        decoding="async"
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
  level?: number;
  avg_level?: number;
  avg_minute?: number;
}

function buildLevelTicks(rows: CurveDatum[]): number[] {
  if (rows.length === 0) return [];
  const ticks: number[] = [];
  const lastIdx = rows.length - 1;
  for (let i = 0; i < rows.length; i += 1) {
    const cur = rows[i];
    if (!cur) continue;
    const prev = ticks[ticks.length - 1];
    if (i === 0 || i === lastIdx || prev === undefined || cur.x - prev >= 1.3) {
      if (i === lastIdx && prev !== undefined && cur.x - prev < 1.0 && ticks.length > 1) {
        ticks.pop();
      }
      ticks.push(cur.x);
    }
  }
  return ticks;
}

function buildPowerCurveConfig(
  data: ChampionDetailResponse,
  mode: "minute" | "level"
): { rows: CurveDatum[]; ticks?: number[]; tickLabel: (x: number) => string; isLevel: boolean } {
  const levelPoints = data.scaling.level_points ?? [];
  if (mode === "level" && levelPoints.length >= 3) {
    const rows: CurveDatum[] = levelPoints
      .map((p) => ({
        x: p.avg_minute ?? p.level,
        y: p.power_per_min,
        level: p.level,
        avg_minute: p.avg_minute,
      }))
      .sort((a, b) => a.x - b.x);
    const labelMap = new Map(rows.map((r) => [r.x, r.level ?? r.x]));
    return {
      rows,
      ticks: buildLevelTicks(rows),
      tickLabel: (x) => `Lv ${labelMap.get(x) ?? Math.round(x)}`,
      isLevel: true,
    };
  }
  return {
    rows: data.scaling.points.map((p) => ({ x: p.minute, y: p.power_per_min, avg_level: p.avg_level })),
    tickLabel: (x) => `${x}m`,
    isLevel: false,
  };
}

function PowerCurveCard({ data }: { data: ChampionDetailResponse }) {
  const [xAxisMode, setXAxisMode] = useState<"minute" | "level">("level");
  const hasLevels = (data.scaling.level_points?.length ?? 0) >= 3;
  const { rows, ticks, tickLabel, isLevel } = buildPowerCurveConfig(data, xAxisMode);

  return (
    <section className="surface-card p-6">
      <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
        <div>
          <h2 className="text-[15px] font-semibold text-white">Power Over the Game</h2>
          <p className="text-xs text-zinc-500 mt-0.5">
            Win chance gained per minute ·{" "}
            <span className="text-zinc-200">{formatScalingLabel(data.scaling.archetype)}</span>
          </p>
        </div>
        {hasLevels && (
          <div className="inline-flex rounded-lg bg-[#07090e] ring-1 ring-white/[0.08] p-0.5 text-xs">
            {(["minute", "level"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setXAxisMode(m)}
                className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${
                  xAxisMode === m ? "bg-[#141824] text-white" : "text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {m === "minute" ? "By Min" : "By Level"}
              </button>
            ))}
          </div>
        )}
      </div>
      <div className="h-[260px] w-full">
        <ResponsiveContainer width="100%" height={260}>
          <AreaChart data={rows} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
            <defs>
              <linearGradient id="powerCurveGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%" stopColor="#34d399" stopOpacity={0.28} />
                <stop offset="95%" stopColor="#34d399" stopOpacity={0.01} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
            <XAxis
              dataKey="x"
              type="number"
              domain={["dataMin", "dataMax"]}
              ticks={ticks}
              stroke="#71717a"
              fontSize={11}
              tickFormatter={(v) => tickLabel(Number(v))}
            />
            <YAxis stroke="#71717a" fontSize={11} tickFormatter={(v) => `${v > 0 ? "+" : ""}${v}%`} />
            <Tooltip
              contentStyle={{ backgroundColor: "#141824", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 10, fontSize: 12 }}
              labelFormatter={(val, payload) => {
                const row = payload[0]?.payload as CurveDatum | undefined;
                if (isLevel) {
                  const lv = row?.level ?? val;
                  return row?.avg_minute !== undefined
                    ? `Level ${lv} · Avg ${row.avg_minute.toFixed(1)}m`
                    : `Level ${lv}`;
                }
                return row?.avg_level ? `Minute ${val} · Avg Lv ${row.avg_level}` : `Minute ${val}`;
              }}
            />
            <ReferenceLine y={0} stroke="rgba(255,255,255,0.22)" label={{ value: "Even (0%)", position: "insideTopRight", fill: "#71717a", fontSize: 10 }} />
            <Area type="monotone" dataKey="y" name="Advantage Gained / min (%)" stroke="#34d399" fill="url(#powerCurveGrad)" strokeWidth={2.2} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function MasteryCurveCard({ data }: { data: ChampionDetailResponse }) {
  const m = data.mastery;
  const masterySub =
    m.floor_wr !== null && m.ceiling_wr !== null && m.mastery_delta !== null
      ? `Low exp ${m.floor_wr.toFixed(1)}% → High exp ${m.ceiling_wr.toFixed(1)}% (${m.mastery_delta >= 0 ? "+" : ""}${m.mastery_delta.toFixed(1)}%)`
      : "More games needed to measure mastery gain";
  return (
    <section className="surface-card p-6">
      <div className="mb-4">
        <h2 className="text-[15px] font-semibold text-white">Win Rate by Mastery / Experience</h2>
        <p className="text-xs text-zinc-500 mt-0.5">{masterySub}</p>
      </div>
      <div className="h-[260px] w-full">
        <ResponsiveContainer width="100%" height={260}>
          <BarChart data={m.buckets} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
            <XAxis dataKey="bucket" stroke="#71717a" fontSize={11} />
            <YAxis domain={[40, 62]} stroke="#71717a" fontSize={11} tickFormatter={(v) => `${v}%`} />
            <Tooltip contentStyle={{ backgroundColor: "#141824", border: "1px solid rgba(255,255,255,0.1)", borderRadius: 10, fontSize: 12 }} />
            <ReferenceLine y={50} stroke="rgba(255,255,255,0.22)" />
            <Bar dataKey="win_rate" name="Win Rate %" fill="#a78bfa" radius={[6, 6, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

function roleButtonClass(isActive: boolean, isDisabled: boolean, isTiny: boolean): string {
  if (isActive) {
    return "bg-emerald-500/15 ring-1 ring-emerald-400/50 text-emerald-300 shadow-[0_0_10px_rgba(52,211,153,0.18)] cursor-pointer";
  }
  if (isDisabled) return "opacity-30 text-zinc-500 cursor-not-allowed";
  if (isTiny) return "opacity-60 hover:opacity-100 hover:bg-white/[0.06] text-zinc-400 hover:text-zinc-200 cursor-pointer";
  return "hover:bg-white/[0.06] text-zinc-400 hover:text-zinc-200 cursor-pointer";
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
  const byRole = new Map(roles.map((r) => [r.role.toUpperCase(), r]));
  const orderedRoles: string[] = ["ALL", ...ROLE_LIST];

  return (
    <div className="inline-flex items-center gap-1 rounded-xl bg-[#07090e]/85 p-1 ring-1 ring-white/[0.08] mt-2.5">
      {orderedRoles.map((role) => {
        const isAll = role === "ALL";
        const row = isAll ? undefined : byRole.get(role);
        const games = row?.games ?? 0;
        const share = row?.pick_share ?? 0;
        const isActive = active === role;
        const isDisabled = !isAll && games === 0;
        const isTiny = !isAll && games > 0 && share < 2;
        const label = formatRole(role);
        const tooltip = isAll
          ? "All Roles"
          : row
          ? `${label}: ${row.games.toLocaleString()} games (${row.pick_share.toFixed(1)}%) · ${row.win_rate.toFixed(1)}% WR`
          : `${label}: No games`;
        return (
          <button
            key={role}
            type="button"
            disabled={isDisabled}
            title={tooltip}
            onClick={() => onSelectRole(role)}
            className={`flex flex-col items-center justify-center gap-1 rounded-lg px-2.5 py-1.5 min-w-[42px] transition-all ${roleButtonClass(
              isActive,
              isDisabled,
              isTiny
            )}`}
          >
            <RoleIcon role={role} size={18} />
            <span className="font-mono tabular-nums text-[10px] leading-none">
              {isAll ? "All" : `${share.toFixed(0)}%`}
            </span>
          </button>
        );
      })}
    </div>
  );
}

type HeroKpi = { label: string; value: string; cls: string; sub?: string; title?: string };

function masteryKpi(delta: number | null): HeroKpi {
  if (delta === null) {
    return { label: "Mastery Gain", value: "—", cls: "text-zinc-500" };
  }
  return {
    label: "Mastery Gain",
    value: `${delta >= 0 ? "+" : ""}${delta.toFixed(1)}%`,
    cls: delta >= 0 ? "text-emerald-300" : "text-rose-300",
  };
}

function buildHeroKpis(c: ChampionDetailResponse["champion"]): HeroKpi[] {
  const blindTier = c.blindability === null ? null : formatBlindPickTier(c.blindability);
  const fitTier = formatTeamFitTier(c.centrality);
  return [
    { label: "Win Rate", value: `${c.win_rate.toFixed(2)}%`, cls: c.win_rate >= 50 ? "text-emerald-400" : "text-rose-400" },
    {
      label: "Blind Pick",
      value: c.blindability === null ? "—" : `${c.blindability.toFixed(0)}/100`,
      sub: blindTier ? blindTier.label : "Low sample",
      cls: blindTier ? blindTier.cls : "text-zinc-500",
      title: "How resilient this champion is against enemy counterpicks relative to their role (0–100). Higher = safer to pick early.",
    },
    {
      label: "Matchup Swing",
      value: c.true_spread_pct === null ? "—" : `${c.true_spread_pct.toFixed(2)}%`,
      sub: c.true_spread_pct === null ? "Low sample" : "WR spread",
      cls: c.true_spread_pct === null ? "text-zinc-500" : "text-white",
      title: "How much win rate swings across matchups (lower = more consistent)",
    },
    {
      label: "Team Fit",
      value: `${c.centrality.toFixed(0)}/100`,
      sub: fitTier.label,
      cls: fitTier.cls,
      title: "How steady this champion's win rate stays across different teammates (0–100). Higher = fits any comp; lower = synergy-driven (swings more with specific allies).",
    },
    masteryKpi(c.mastery_delta),
  ];
}

function CounterSpreadStrip({ roleSpreads, ownRole }: { roleSpreads: Record<string, number>; ownRole: string }) {
  const entries = ROLE_LIST.map((r) => ({ role: r, val: roleSpreads[r] ?? 0 })).filter((e) => e.val > 0);
  if (entries.length === 0) return null;
  const maxVal = Math.max(...entries.map((e) => e.val), 0.1);
  const own = ownRole.toUpperCase();
  return (
    <div className="relative border-t border-white/[0.06] px-6 sm:px-7 py-3 flex flex-wrap items-center gap-x-5 gap-y-2 bg-[#07090e]/40">
      <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
        Counter Spread by Enemy Role
      </span>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
        {entries.map(({ role, val }) => {
          const isOwn = role === own;
          const pct = Math.min(100, (val / maxVal) * 100);
          return (
            <div key={role} className="flex items-center gap-1.5" title={`${formatRole(role)}: ±${val.toFixed(2)}% WR spread`}>
              <RoleIcon role={role} size={14} />
              <div className="w-14 h-1.5 rounded-full bg-white/[0.06] overflow-hidden">
                <div
                  className={`h-full rounded-full ${isOwn ? "bg-emerald-400" : "bg-sky-400/60"}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
              <span className={`text-[11px] font-mono tabular-nums ${isOwn ? "text-zinc-200 font-medium" : "text-zinc-400"}`}>
                ±{val.toFixed(2)}%
              </span>
            </div>
          );
        })}
      </div>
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
  const kpis = buildHeroKpis(c);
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
            <img src={c.icon_url} alt={c.name} width={72} height={72} decoding="async" className="w-[72px] h-[72px] rounded-2xl ring-1 ring-white/15 shadow-xl object-cover bg-[#141824] shrink-0" />
          ) : (
            <div className="w-[72px] h-[72px] rounded-2xl ring-1 ring-white/15 bg-[#141824] flex items-center justify-center text-lg font-semibold text-zinc-300 shrink-0">
              {c.name.slice(0, 2)}
            </div>
          )}
          <div>
            <h1 className="text-3xl font-semibold tracking-tight text-white">{c.name}</h1>
            <RoleSelectorBar
              roles={data.role_distribution}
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
                {kpi.label}
              </div>
              <div className={`text-lg font-mono tabular-nums font-semibold mt-1 ${kpi.cls}`}>{kpi.value}</div>
              {kpi.sub && <div className="text-[10px] text-zinc-500 mt-0.5 whitespace-nowrap">{kpi.sub}</div>}
            </div>
          ))}
        </div>
      </div>
      <CounterSpreadStrip roleSpreads={c.role_spreads} ownRole={c.role} />
    </section>
  );
}

function useChampionData(champId: number, q: string) {
  const [retryTick, setRetryTick] = useState(0);
  const [req, setReq] = useState<{ key: string; state: AsyncState<ChampionDetailResponse> }>({
    key: "",
    state: { status: "loading" },
  });
  useEffect(() => {
    if (!champId) return;
    let active = true;
    const path = `/api/v1/champions/${champId}${q}`;
    const snap = readSessionCache<ChampionDetailResponse>(path);
    if (snap && retryTick === 0) {
      void Promise.resolve().then(() => {
        if (active) setReq({ key: q, state: { status: "ready", data: snap } });
      });
    }
    apiFetch<ChampionDetailResponse>(path)
      .then((data) => {
        if (active) setReq({ key: q, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active && (!snap || retryTick > 0)) {
          setReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed to load champion" } });
        }
      });
    return () => {
      active = false;
    };
  }, [champId, q, retryTick]);
  return {
    data: req.state.status === "ready" ? req.state.data : null,
    error: req.key === q && req.state.status === "error" ? req.state.error : null,
    loading: Boolean(champId) && (req.key !== q || req.state.status === "loading"),
    retry: () => {
      setReq({ key: "", state: { status: "loading" } });
      setRetryTick((t) => t + 1);
    },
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
        if (active) setReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed to load filtered items" } });
      });
    return () => {
      active = false;
    };
  }, [champId, q, enabled]);
  return {
    override: enabled && req.state.status === "ready" ? req.state.data : null,
    error: enabled && req.key === q && req.state.status === "error" ? req.state.error : null,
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

function ChampionStatusView({ error, onRetry }: { error: string | null; onRetry: () => void }) {
  if (error === null) {
    return <ChampionDetailSkeleton />;
  }
  return (
    <div className="surface-card py-20 px-6 text-center space-y-3">
      <div className="text-sm text-rose-300">Failed to load champion analytics: {error}</div>
      <button
        type="button"
        onClick={onRetry}
        className="rounded-lg bg-white/[0.06] px-3.5 py-1.5 text-xs font-medium text-zinc-200 ring-1 ring-white/[0.1] hover:bg-white/[0.1] transition-colors cursor-pointer"
      >
        Retry
      </button>
    </div>
  );
}

function ItemsErrorNotice({ error }: { error: string | null }) {
  if (error === null) return null;
  return (
    <div className="rounded-lg border border-rose-500/25 bg-rose-500/10 px-4 py-2 text-xs text-rose-200">
      Could not update filtered items ({error}). Showing unfiltered build data.
    </div>
  );
}

function ChampionAnalyticsBody({
  data,
  champId,
  activeRole,
  loading,
  context,
  onContextChange,
  itemSlots,
  selectedItems,
  onToggleItem,
  onClearSelected,
  itemsError,
  itemsLoading,
  conditionedMatches,
  onSelectRole,
}: {
  data: ChampionDetailResponse;
  champId: number;
  activeRole: string;
  loading: boolean;
  context: string;
  onContextChange: (ctx: string) => void;
  itemSlots: ItemSlotRow[];
  selectedItems: Record<number, number>;
  onToggleItem: (slotIndex: number, itemId: number) => void;
  onClearSelected: () => void;
  itemsError: string | null;
  itemsLoading: boolean;
  conditionedMatches: number | null;
  onSelectRole: (role: string) => void;
}) {
  return (
    <div className={`space-y-6 transition-opacity ${loading ? "opacity-70" : "opacity-100"}`}>
      <ChampionHero data={data} activeRole={activeRole} onSelectRole={onSelectRole} />
      <ItemsErrorNotice error={itemsError} />
      <ItemWPATable
        slots={itemSlots}
        context={context}
        onContextChange={onContextChange}
        showContextBar={true}
        selectedItems={selectedItems}
        onToggleItem={onToggleItem}
        onClearSelected={onClearSelected}
        loading={itemsLoading}
        conditionedMatches={conditionedMatches}
      />
      {data.runes.primary_trees.length > 0 && (
        <RuneTreePanel
          champId={champId}
          primaryTrees={data.runes.primary_trees}
          secondaryTrees={data.runes.secondary_trees_grid}
          statShardGrid={data.runes.stat_shard_grid}
        />
      )}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <PowerCurveCard data={data} />
        <MasteryCurveCard data={data} />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <PairCard title="Best Synergies" subtitle="Best teammates" rows={data.synergies} champId={champId} myRole={activeRole} />
        <PairCard
          title="Worst Synergies"
          subtitle="Teammates to avoid pairing with"
          rows={data.anti_synergies ?? []}
          champId={champId}
          myRole={activeRole}
        />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <PairCard title="Strong Against (Lane)" subtitle="Best lane matchups" rows={data.counters_strong} champId={champId} myRole={activeRole} linkMatchup />
        <PairCard title="Weak Against (Lane)" subtitle="Hardest lane matchups" rows={data.counters_weak} champId={champId} myRole={activeRole} linkMatchup />
      </div>
      {data.offlane_counters && data.offlane_counters.length > 0 && (
        <OfflaneCountersTable
          champId={champId}
          myRole={activeRole !== "ALL" ? activeRole : data.champion.role}
          rows={data.offlane_counters}
        />
      )}
    </div>
  );
}

function resolveChampionActiveRole(
  urlRole: string | null,
  data: ChampionDetailResponse | null
): string {
  if (urlRole) return urlRole;
  return data?.champion.active_role ?? data?.champion.role ?? "ALL";
}

function serializeSelectedItems(items: Record<number, number>): string {
  return Object.entries(items)
    .sort(([a], [b]) => Number(a) - Number(b))
    .map(([s, id]) => `${s}:${id}`)
    .join(",");
}

export default function ChampionDetailPage() {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const router = useRouter();
  const champId = Number(params.id);
  const { filters } = useFilters();
  const [context, setContext] = useState("all");
  const [selectionState, setSelectionState] = useState<{ champId: number; items: Record<number, number> }>({
    champId,
    items: {},
  });
  const selectedItems = useMemo(
    () => (selectionState.champId === champId ? selectionState.items : {}),
    [selectionState, champId]
  );

  const rawRole = searchParams.get("role");
  const urlRole = rawRole ? rawRole.toUpperCase() : null;
  const filterParams = {
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
    role: urlRole ?? "PRIMARY",
  };
  const baseQuery = buildQuery(filterParams);
  const selectedParam = useMemo(() => serializeSelectedItems(selectedItems), [selectedItems]);
  const itemsOverrideActive = context !== "all" || Boolean(selectedParam);
  const itemsQuery = buildQuery({ ...filterParams, context, selected: selectedParam || undefined });

  const { data, error, loading, retry } = useChampionData(champId, baseQuery);
  const { override, error: itemsError, loading: itemsLoading } = useScopedItems(champId, itemsQuery, itemsOverrideActive);
  const itemSlots = override?.item_slots ?? data?.item_slots ?? [];
  const conditionedMatches = resolveConditionedMatches(selectedParam, override);
  const activeRole = resolveChampionActiveRole(urlRole, data);

  const handleToggleItem = (slotIndex: number, itemId: number) =>
    setSelectionState((prev) => toggleSlotSelection(prev, champId, slotIndex, itemId));

  const handleClearSelected = () => setSelectionState({ champId, items: {} });

  return (
    <div className="min-h-screen bg-[#07090e]">
      <FilterBar showRole={false} />
      <main className="max-w-[1380px] mx-auto px-5 sm:px-8 py-7 space-y-6">
        <div className="flex items-center gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400 hover:text-white transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            All Champions
          </Link>
          {loading && data !== null && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-2.5 py-0.5 text-[11px] font-medium text-zinc-300">
              <Loader2 className="h-3 w-3 animate-spin text-emerald-400" />
              Updating…
            </span>
          )}
        </div>

        {data === null ? (
          <ChampionStatusView error={error} onRetry={retry} />
        ) : (
          <ChampionAnalyticsBody
            data={data}
            champId={champId}
            activeRole={activeRole}
            loading={loading}
            context={context}
            onContextChange={setContext}
            itemSlots={itemSlots}
            selectedItems={selectedItems}
            onToggleItem={handleToggleItem}
            onClearSelected={handleClearSelected}
            itemsError={itemsError}
            itemsLoading={itemsLoading}
            conditionedMatches={conditionedMatches}
            onSelectRole={(role) => {
              router.replace(`/champions/${champId}?role=${encodeURIComponent(role)}`, { scroll: false });
              setSelectionState({ champId, items: {} });
            }}
          />
        )}
      </main>
    </div>
  );
}
