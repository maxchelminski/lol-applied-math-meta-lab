"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Loader2, Lock, X } from "lucide-react";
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
import { RoleIcon } from "@/components/RoleIcon";
import { SpectralSkeleton } from "@/components/Skeletons";
import {
  apiFetch,
  AsyncState,
  buildQuery,
  cancelPrefetch,
  DraftRecommendation,
  readSessionCache,
  schedulePrefetch,
  SpectralResponse,
} from "@/lib/api";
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

interface DraftPick {
  champion_id: number;
  role: string;
}

interface DraftCandidateOption {
  champion_id: number;
  name: string;
  icon_url: string;
  defaultRole: string;
}

const DRAFT_ROLES = [
  { value: "TOP", title: "Top" },
  { value: "JUNGLE", title: "Jungle" },
  { value: "MID", title: "Mid" },
  { value: "BOT", title: "Bot" },
  { value: "SUPPORT", title: "Support" },
] as const;

const TARGET_ROLES = [
  { value: "ALL", title: "All Roles" },
  ...DRAFT_ROLES,
] as const;

function pickInitialRole(defaultRole: string, takenRoles: Set<string>): string {
  const normalized = defaultRole.toUpperCase();
  if (DRAFT_ROLES.some((r) => r.value === normalized) && !takenRoles.has(normalized)) {
    return normalized;
  }
  return DRAFT_ROLES.find((r) => !takenRoles.has(r.value))?.value ?? "";
}

const DRAFT_SIDE_STYLES = {
  ally: {
    border: "border-emerald-500/20",
    dot: "bg-emerald-400",
    title: "text-emerald-300",
    label: "Blue Side · Allies",
    empty: "No allies locked in yet.",
    chipBorder: "border-emerald-400/25",
    activeRole: "bg-emerald-500/20 ring-1 ring-emerald-400/40",
    lockActive: "bg-emerald-500/20 text-emerald-200 ring-emerald-400/40 hover:bg-emerald-500/30 cursor-pointer",
  },
  enemy: {
    border: "border-rose-500/20",
    dot: "bg-rose-400",
    title: "text-rose-300",
    label: "Red Side · Enemies",
    empty: "No enemies locked in yet.",
    chipBorder: "border-rose-400/25",
    activeRole: "bg-rose-500/20 ring-1 ring-rose-400/40",
    lockActive: "bg-rose-500/20 text-rose-200 ring-rose-400/40 hover:bg-rose-500/30 cursor-pointer",
  },
} as const;

function DraftSideBuilder({
  side,
  picks,
  champions,
  nodeById,
  excludeIds,
  onLockIn,
  onRemove,
  onClear,
}: {
  side: "ally" | "enemy";
  picks: DraftPick[];
  champions: DraftCandidateOption[];
  nodeById: Map<number, SpectralResponse["nodes"][number]>;
  excludeIds: number[];
  onLockIn: (pick: DraftPick) => void;
  onRemove: (championId: number) => void;
  onClear: () => void;
}) {
  const [pendingChampId, setPendingChampId] = useState<number | undefined>(undefined);
  const [pendingRole, setPendingRole] = useState("");
  const st = DRAFT_SIDE_STYLES[side];
  const takenRoles = useMemo(() => new Set(picks.map((p) => p.role)), [picks]);
  const isFull = picks.length >= 5;
  const canLock = !isFull && pendingChampId !== undefined && pendingRole !== "";

  const pickerItems = useMemo(
    () => champions.map((c) => ({ champion_id: c.champion_id, name: c.name, icon_url: c.icon_url })),
    [champions]
  );

  const lockBtnCls = canLock
    ? st.lockActive
    : "bg-white/[0.03] text-zinc-600 ring-white/[0.06] cursor-not-allowed";

  const handleSelectChamp = (cid: number) => {
    setPendingChampId(cid);
    const match = champions.find((c) => c.champion_id === cid);
    setPendingRole(pickInitialRole(match?.defaultRole ?? "", takenRoles));
  };

  const handleLock = () => {
    if (!canLock) return;
    onLockIn({ champion_id: pendingChampId, role: pendingRole });
    setPendingChampId(undefined);
    setPendingRole("");
  };

  return (
    <div className={`rounded-xl bg-[#07090e] border ${st.border} p-5 space-y-4`}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className={`h-2 w-2 rounded-full ${st.dot}`} />
          <span className={`text-xs font-semibold uppercase tracking-wider ${st.title}`}>
            {st.label} ({picks.length}/5)
          </span>
        </div>
        {picks.length > 0 && (
          <button
            type="button"
            onClick={onClear}
            className="text-[11px] text-zinc-500 hover:text-zinc-200 transition-colors cursor-pointer"
          >
            Clear
          </button>
        )}
      </div>

      <div className="space-y-2.5">
        <ChampionPicker
          champions={pickerItems}
          value={pendingChampId}
          excludeIds={excludeIds}
          disabled={isFull}
          onSelect={handleSelectChamp}
          placeholder={isFull ? "Team full (5/5)" : "1. Select champion…"}
          className="w-full"
        />

        <div className="flex items-center gap-2">
          <div className="inline-flex flex-1 rounded-lg bg-[#0e1118] border border-white/[0.07] p-0.5 gap-0.5">
            {DRAFT_ROLES.map((r) => {
              const taken = takenRoles.has(r.value);
              const active = !taken && pendingRole === r.value;
              return (
                <button
                  key={r.value}
                  type="button"
                  disabled={taken || isFull}
                  title={taken ? `${r.title} (taken)` : r.title}
                  aria-label={r.title}
                  aria-pressed={active}
                  onClick={() => setPendingRole(r.value)}
                  className={`flex-1 flex items-center justify-center py-1.5 rounded-md transition-all ${
                    taken || isFull
                      ? "opacity-25 cursor-not-allowed"
                      : active
                      ? `${st.activeRole} cursor-pointer`
                      : "hover:bg-white/[0.04] cursor-pointer"
                  }`}
                >
                  <RoleIcon
                    role={r.value}
                    size={16}
                    className={active ? "opacity-100 brightness-125" : "opacity-55"}
                  />
                </button>
              );
            })}
          </div>
          <button
            type="button"
            disabled={!canLock}
            onClick={handleLock}
            className={`inline-flex h-9 items-center gap-1.5 rounded-lg px-3.5 text-xs font-semibold ring-1 transition-all shrink-0 ${lockBtnCls}`}
          >
            <Lock className="w-3.5 h-3.5" />
            Lock In
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2 min-h-[42px]">
        {picks.length === 0 ? (
          <span className="text-xs text-zinc-600 self-center">{st.empty}</span>
        ) : (
          picks.map((pick) => {
            const n = nodeById.get(pick.champion_id);
            if (!n) return null;
            return (
              <span
                key={pick.champion_id}
                className={`inline-flex items-center gap-2 rounded-lg bg-[#141824] border ${st.chipBorder} pl-1.5 pr-2 py-1 text-xs text-zinc-100`}
              >
                {n.icon_url ? (
                  <img
                    src={n.icon_url}
                    alt={n.name}
                    className="w-6 h-6 rounded-md object-cover"
                  />
                ) : null}
                <span className="font-medium">{n.name}</span>
                <span title={pick.role} className="inline-flex items-center">
                  <RoleIcon role={pick.role} size={14} className="opacity-80" />
                </span>
                <button
                  type="button"
                  onClick={() => onRemove(pick.champion_id)}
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
  );
}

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
          <div className="text-emerald-300 font-semibold">{n.blindability !== null ? n.blindability.toFixed(0) : "—"}</div>
        </div>
        <div>
          <div className="text-[9.5px] uppercase font-sans text-zinc-500">Games</div>
          <div className="text-zinc-200">{n.games.toLocaleString()}</div>
        </div>
      </div>
    </div>
  );
}

function RecommendedPickCard({
  rec,
  pickingSide,
  disabled,
  onLockIn,
}: {
  rec: DraftRecommendation;
  pickingSide: "ally" | "enemy";
  disabled: boolean;
  onLockIn: (pick: DraftPick) => void;
}) {
  const isBlue = pickingSide === "ally";
  const btnCls = disabled
    ? "bg-white/[0.03] text-zinc-600 ring-white/[0.06] cursor-not-allowed"
    : isBlue
    ? "bg-emerald-500/12 text-emerald-300 ring-emerald-400/30 hover:bg-emerald-500/22 cursor-pointer"
    : "bg-rose-500/12 text-rose-300 ring-rose-400/30 hover:bg-rose-500/22 cursor-pointer";
  const hoverBorder = isBlue ? "hover:border-emerald-400/40" : "hover:border-rose-400/40";
  return (
    <div className={`rounded-xl bg-[#07090e] border border-white/[0.07] ${hoverBorder} p-4 transition-all space-y-3.5 group`}>
      <div className="flex items-center justify-between gap-2">
        <Link
          href={`/champions/${rec.champion_id}?role=${encodeURIComponent(rec.role)}`}
          onMouseEnter={() => schedulePrefetch(`/api/v1/champions/${rec.champion_id}?role=${encodeURIComponent(rec.role)}`, 100)}
          onMouseLeave={cancelPrefetch}
          onTouchStart={() => schedulePrefetch(`/api/v1/champions/${rec.champion_id}?role=${encodeURIComponent(rec.role)}`, 0)}
          className="flex items-center gap-3 min-w-0"
        >
          {rec.icon_url ? (
            <img
              src={rec.icon_url}
              alt={rec.name}
              width={40}
              height={40}
              loading="lazy"
              decoding="async"
              className="w-10 h-10 rounded-lg ring-1 ring-white/10 object-cover bg-[#141824] shrink-0"
            />
          ) : (
            <div className="w-10 h-10 rounded-lg ring-1 ring-white/10 bg-[#141824] shrink-0" />
          )}
          <div className="min-w-0">
            <div className="text-sm font-semibold text-white group-hover:text-emerald-300 transition-colors truncate">
              {rec.name}
            </div>
            <span title={rec.role} className="inline-flex items-center mt-0.5">
              <RoleIcon role={rec.role} size={14} className="opacity-75" />
            </span>
          </div>
        </Link>
        <span
          className={`text-sm font-mono tabular-nums font-semibold shrink-0 ${
            rec.total_score >= 0 ? "text-emerald-400" : "text-rose-400"
          }`}
        >
          {rec.total_score >= 0 ? "+" : ""}
          {rec.total_score.toFixed(2)}
        </span>
      </div>

      <div className="space-y-2 pt-3 border-t border-white/[0.05]">
        <ScoreMeter label="Synergy" value={rec.synergy_score} accent="#34d399" />
        <ScoreMeter label="Matchup" value={rec.counter_score} accent="#fb7185" />
        <ScoreMeter label="Comp Fit" value={rec.comp_fit_score} accent="#818cf8" />
        <ScoreMeter label="Blind" value={rec.blind_bonus} accent="#fbbf24" />
      </div>

      <button
        type="button"
        disabled={disabled}
        onClick={() => onLockIn({ champion_id: rec.champion_id, role: rec.role })}
        className={`w-full inline-flex h-8 items-center justify-center gap-1.5 rounded-lg text-[11px] font-semibold ring-1 transition-all ${btnCls}`}
      >
        <Lock className="w-3 h-3" />
        {disabled ? "Team Full" : `Lock In (${isBlue ? "Blue" : "Red"})`}
      </button>
    </div>
  );
}

function RecommendationsHeader({
  isFirstPick,
  pickingSide,
  targetRole,
  onTargetRoleChange,
  loading,
}: {
  isFirstPick: boolean;
  pickingSide: "ally" | "enemy";
  targetRole: string;
  onTargetRoleChange: (role: string) => void;
  loading: boolean;
}) {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <div className="inline-flex rounded-lg bg-[#07090e] border border-white/[0.07] p-0.5 gap-0.5">
        {TARGET_ROLES.map((r) => {
          const active = targetRole === r.value;
          return (
            <button
              key={r.value}
              type="button"
              title={r.title}
              aria-label={r.title}
              aria-pressed={active}
              onClick={() => onTargetRoleChange(r.value)}
              className={`flex h-8 w-8 items-center justify-center rounded-md transition-all cursor-pointer ${
                active ? "bg-emerald-500/20 ring-1 ring-emerald-400/40" : "hover:bg-white/[0.05]"
              }`}
            >
              <RoleIcon
                role={r.value}
                size={16}
                className={active ? "opacity-100 brightness-125" : "opacity-45 hover:opacity-80"}
              />
            </button>
          );
        })}
      </div>
      <div>
        <h3 className="inline-flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-300">
          {isFirstPick ? (
            "Optimal First Picks (Blind)"
          ) : (
            <>
              <span
                className={`h-2 w-2 rounded-full ${
                  pickingSide === "ally" ? "bg-emerald-400" : "bg-rose-400"
                }`}
              />
              Recommended Picks · {pickingSide === "ally" ? "Blue Side" : "Red Side"}
            </>
          )}
          {loading && (
            <span className="inline-flex items-center gap-1 rounded-full bg-white/[0.06] px-2 py-0.5 text-[10px] font-medium normal-case tracking-normal text-zinc-300">
              <Loader2 className="h-3 w-3 animate-spin text-emerald-400" />
              Updating…
            </span>
          )}
        </h3>
        {isFirstPick && (
          <p className="text-[11px] text-zinc-500 mt-0.5">
            Prioritizes blind safety, team-comp flexibility, and multi-role flex value.
          </p>
        )}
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

function SpectralScatterCard({
  title,
  subtitle,
  nodes,
  chartKey,
  xKey,
  xName,
  xDomain,
  xTickFormatter,
  yKey,
  yName,
  yDomain,
  yTickFormatter,
}: {
  title: string;
  subtitle: string;
  nodes: SpectralResponse["nodes"];
  chartKey: string;
  xKey: "fiedler" | "games";
  xName: string;
  xDomain: [number | string | ((v: number) => number), number | string | ((v: number) => number)];
  xTickFormatter?: (v: number) => string;
  yKey: "dim3" | "centrality";
  yName: string;
  yDomain: [number | string | ((v: number) => number), number | string | ((v: number) => number)];
  yTickFormatter?: (v: number) => string;
}) {
  return (
    <section className="surface-card p-6">
      <h2 className="text-[15px] font-semibold text-white">{title}</h2>
      <p className="text-xs text-zinc-500 mt-0.5 mb-4">{subtitle}</p>
      <div className="h-[400px] w-full">
        <ResponsiveContainer width="100%" height={400}>
          <ScatterChart margin={{ top: 18, right: 20, left: -8, bottom: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.05)" />
            <XAxis
              type="number"
              dataKey={xKey}
              name={xName}
              domain={xDomain}
              stroke="#71717a"
              fontSize={11}
              tickFormatter={xTickFormatter}
            />
            <YAxis
              type="number"
              dataKey={yKey}
              name={yName}
              domain={yDomain}
              stroke="#71717a"
              fontSize={11}
              tickFormatter={yTickFormatter}
            />
            <Tooltip
              cursor={{ strokeDasharray: "3 3", stroke: "rgba(255,255,255,0.18)" }}
              content={<SpectralScatterTooltip />}
            />
            <Scatter
              data={nodes}
              shape={(props: { cx?: number; cy?: number; payload?: SpectralResponse["nodes"][number] }) => (
                <ChampionIconDot cx={props.cx} cy={props.cy} payload={props.payload} chartKey={chartKey} />
              )}
            />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

type SpectralTab = "draft" | "topology" | "clusters";

function ClustersTabView({ clusters }: { clusters: SpectralResponse["clusters"] }) {
  return (
    <div className="space-y-4">
      <p className="text-[13px] text-zinc-400">
        Groups of champions that naturally pair well together in the selected date range.
      </p>
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-5">
        {clusters.map((cl) => (
          <div key={cl.cluster_id} className="surface-card p-6 space-y-4">
            <div className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-2.5 text-[15px] font-semibold text-white">
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ backgroundColor: CLUSTER_COLORS[cl.cluster_id % CLUSTER_COLORS.length] }}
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
  );
}

function SpectralTabContent({
  tab,
  data,
  allies,
  enemies,
  pickingSide,
  setPickingSide,
  targetRole,
  setTargetRole,
  recs,
  recsLoading,
  pickerChampions,
  nodeById,
  excludedIds,
  onLockAlly,
  onRemoveAlly,
  onClearAllies,
  onLockEnemy,
  onRemoveEnemy,
  onClearEnemies,
}: {
  tab: SpectralTab;
  data: SpectralResponse;
  allies: DraftPick[];
  enemies: DraftPick[];
  pickingSide: "ally" | "enemy";
  setPickingSide: (s: "ally" | "enemy") => void;
  targetRole: string;
  setTargetRole: (r: string) => void;
  recs: DraftRecommendation[];
  recsLoading: boolean;
  pickerChampions: DraftCandidateOption[];
  nodeById: Map<number, SpectralResponse["nodes"][number]>;
  excludedIds: number[];
  onLockAlly: (pick: DraftPick) => void;
  onRemoveAlly: (cid: number) => void;
  onClearAllies: () => void;
  onLockEnemy: (pick: DraftPick) => void;
  onRemoveEnemy: (cid: number) => void;
  onClearEnemies: () => void;
}) {
  switch (tab) {
    case "draft":
      return (
        <section className="surface-card p-6 space-y-6">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-5 border-b border-white/[0.07]">
            <div>
              <h2 className="text-[16px] font-semibold text-white">5v5 Draft Board</h2>
              <p className="text-xs text-zinc-500 mt-0.5">
                Ranked by synergy, matchups, team fit, and blind safety.
              </p>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">Picking</span>
              <div className="inline-flex rounded-lg bg-[#07090e] border border-white/[0.07] p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setPickingSide("ally")}
                  className={`px-3 py-1.5 rounded-md font-medium transition-all cursor-pointer ${
                    pickingSide === "ally"
                      ? "bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-400/40"
                      : "text-zinc-500 hover:text-zinc-200"
                  }`}
                >
                  Blue
                </button>
                <button
                  type="button"
                  onClick={() => setPickingSide("enemy")}
                  className={`px-3 py-1.5 rounded-md font-medium transition-all cursor-pointer ${
                    pickingSide === "enemy"
                      ? "bg-rose-500/20 text-rose-300 ring-1 ring-rose-400/40"
                      : "text-zinc-500 hover:text-zinc-200"
                  }`}
                >
                  Red
                </button>
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <DraftSideBuilder
              side="ally"
              picks={allies}
              champions={pickerChampions}
              nodeById={nodeById}
              excludeIds={excludedIds}
              onLockIn={onLockAlly}
              onRemove={onRemoveAlly}
              onClear={onClearAllies}
            />
            <DraftSideBuilder
              side="enemy"
              picks={enemies}
              champions={pickerChampions}
              nodeById={nodeById}
              excludeIds={excludedIds}
              onLockIn={onLockEnemy}
              onRemove={onRemoveEnemy}
              onClear={onClearEnemies}
            />
          </div>

          <div className="space-y-3">
            <RecommendationsHeader
              isFirstPick={allies.length === 0 && enemies.length === 0}
              pickingSide={pickingSide}
              targetRole={targetRole}
              onTargetRoleChange={setTargetRole}
              loading={recsLoading}
            />
            <div
              className={`grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 transition-opacity ${
                recsLoading ? "opacity-50 pointer-events-none" : "opacity-100"
              }`}
            >
              {recs.map((r) => (
                <RecommendedPickCard
                  key={r.champion_id}
                  rec={r}
                  pickingSide={pickingSide}
                  disabled={(pickingSide === "ally" ? allies : enemies).length >= 5}
                  onLockIn={pickingSide === "ally" ? onLockAlly : onLockEnemy}
                />
              ))}
            </div>
          </div>
        </section>
      );
    case "topology":
      return (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <SpectralScatterCard
            title="Synergy Map"
            subtitle="Champions closer together tend to win more on the same team."
            nodes={data.nodes}
            chartKey="fiedler"
            xKey="fiedler"
            xName="Comp Style Axis 1"
            xDomain={["dataMin - 0.06", "dataMax + 0.06"]}
            xTickFormatter={(v) => v.toFixed(2)}
            yKey="dim3"
            yName="Comp Style Axis 2"
            yDomain={["dataMin - 0.06", "dataMax + 0.06"]}
            yTickFormatter={(v) => v.toFixed(2)}
          />
          <SpectralScatterCard
            title="Team Fit vs Popularity"
            subtitle="Higher score (0–100) means a champion works well alongside many different teammates."
            nodes={data.nodes}
            chartKey="flex"
            xKey="games"
            xName="Games"
            xDomain={[(min) => Math.max(0, Math.floor(min - 80)), (max) => Math.ceil(max + 80)]}
            yKey="centrality"
            yName="Draft Flex"
            yDomain={[(min) => Math.max(0, Math.floor(min - 6)), 104]}
          />
        </div>
      );
    case "clusters":
      return <ClustersTabView clusters={data.clusters} />;
    default: {
      const _exhaustive: never = tab;
      return _exhaustive;
    }
  }
}

export default function SpectralPage() {
  const { filters } = useFilters();
  const [tab, setTab] = useState<SpectralTab>("draft");
  const q = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
  });
  const [retryTick, setRetryTick] = useState(0);
  const [specReq, setSpecReq] = useState<{ key: string; state: AsyncState<SpectralResponse> }>({
    key: "",
    state: { status: "loading" },
  });
  const [allies, setAllies] = useState<DraftPick[]>([]);
  const [enemies, setEnemies] = useState<DraftPick[]>([]);
  const [pickingSide, setPickingSide] = useState<"ally" | "enemy">("ally");
  const [targetRole, setTargetRole] = useState("ALL");
  const [recsReq, setRecsReq] = useState<{ key: string; items: DraftRecommendation[] }>({
    key: "",
    items: [],
  });

  useEffect(() => {
    let active = true;
    const path = `/api/v1/spectral${q}`;
    const snap = readSessionCache<SpectralResponse>(path);
    if (snap && retryTick === 0) {
      void Promise.resolve().then(() => {
        if (active) setSpecReq({ key: q, state: { status: "ready", data: snap } });
      });
    }
    apiFetch<SpectralResponse>(path)
      .then((data) => {
        if (active) setSpecReq({ key: q, state: { status: "ready", data } });
      })
      .catch((err: unknown) => {
        if (active && (!snap || retryTick > 0)) {
          setSpecReq({ key: q, state: { status: "error", error: err instanceof Error ? err.message : "Failed to load" } });
        }
      });
    return () => {
      active = false;
    };
  }, [q, retryTick]);

  const loading = specReq.key !== q || specReq.state.status === "loading";
  const specError = specReq.key === q && specReq.state.status === "error" ? specReq.state.error : null;
  const data = specReq.state.status === "ready" ? specReq.state.data : null;

  const recKey = useMemo(() => {
    const aKey = allies.map((p) => `${p.champion_id}:${p.role}`).join(",");
    const eKey = enemies.map((p) => `${p.champion_id}:${p.role}`).join(",");
    return `${q}|${pickingSide}|${targetRole}|${aKey}|${eKey}`;
  }, [q, pickingSide, targetRole, allies, enemies]);

  useEffect(() => {
    let active = true;
    const activeAllies = pickingSide === "ally" ? allies : enemies;
    const activeEnemies = pickingSide === "ally" ? enemies : allies;
    apiFetch<{ recommendations: DraftRecommendation[] }>("/api/v1/draft/recommend", {
      method: "POST",
      body: JSON.stringify({
        allies: activeAllies.map((p) => p.champion_id),
        enemies: activeEnemies.map((p) => p.champion_id),
        ally_roles: Object.fromEntries(activeAllies.map((p) => [p.champion_id, p.role])),
        enemy_roles: Object.fromEntries(activeEnemies.map((p) => [p.champion_id, p.role])),
        target_role: targetRole,
        start_date: filters.startDate,
        end_date: filters.endDate,
        tier: filters.tier,
        region: filters.region,
      }),
    })
      .then((r) => {
        if (active) setRecsReq({ key: recKey, items: r.recommendations });
      })
      .catch(() => {
        if (active) setRecsReq((prev) => ({ ...prev, key: recKey }));
      });
    return () => {
      active = false;
    };
  }, [
    allies,
    enemies,
    pickingSide,
    targetRole,
    recKey,
    filters.startDate,
    filters.endDate,
    filters.tier,
    filters.region,
  ]);

  const recs = recsReq.items;
  const recsLoading = recsReq.key !== recKey;

  const pickerChampions = useMemo<DraftCandidateOption[]>(
    () =>
      (data?.nodes ?? []).map((n) => ({
        champion_id: n.champion_id,
        name: n.name,
        icon_url: n.icon_url,
        defaultRole: n.role,
      })),
    [data]
  );

  const nodeById = useMemo(() => {
    const map = new Map<number, SpectralResponse["nodes"][number]>();
    (data?.nodes ?? []).forEach((n) => map.set(n.champion_id, n));
    return map;
  }, [data]);

  const lockInPick = (pick: DraftPick, setter: React.Dispatch<React.SetStateAction<DraftPick[]>>) => {
    setter((prev) => (prev.some((p) => p.champion_id === pick.champion_id) || prev.length >= 5 ? prev : [...prev, pick]));
  };

  const excludedIds = [
    ...allies.map((p) => p.champion_id),
    ...enemies.map((p) => p.champion_id),
  ];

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
              Pick suggestions &amp; team synergies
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
          specError !== null && !loading ? (
            <div className="surface-card py-20 px-6 text-center space-y-3">
              <div className="text-sm text-rose-300">Failed to load draft &amp; synergy data: {specError}</div>
              <button
                type="button"
                onClick={() => {
                  setSpecReq({ key: "", state: { status: "loading" } });
                  setRetryTick((t) => t + 1);
                }}
                className="rounded-lg bg-white/[0.06] px-3.5 py-1.5 text-xs font-medium text-zinc-200 ring-1 ring-white/[0.1] hover:bg-white/[0.1] transition-colors cursor-pointer"
              >
                Retry
              </button>
            </div>
          ) : (
            <SpectralSkeleton />
          )
        ) : (
          <SpectralTabContent
            tab={tab}
            data={data}
            allies={allies}
            enemies={enemies}
            pickingSide={pickingSide}
            setPickingSide={setPickingSide}
            targetRole={targetRole}
            setTargetRole={setTargetRole}
            recs={recs}
            recsLoading={recsLoading}
            pickerChampions={pickerChampions}
            nodeById={nodeById}
            excludedIds={excludedIds}
            onLockAlly={(pick) => lockInPick(pick, setAllies)}
            onRemoveAlly={(cid) => setAllies((prev) => prev.filter((p) => p.champion_id !== cid))}
            onClearAllies={() => setAllies([])}
            onLockEnemy={(pick) => lockInPick(pick, setEnemies)}
            onRemoveEnemy={(cid) => setEnemies((prev) => prev.filter((p) => p.champion_id !== cid))}
            onClearEnemies={() => setEnemies([])}
          />
        )}
      </main>
    </div>
  );
}
