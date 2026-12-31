export type AsyncState<T> =
  | { status: "loading" }
  | { status: "error"; error: string }
  | { status: "ready"; data: T };

export function assertNever(value: never): never {
  throw new Error(`Unhandled variant: ${String(value)}`);
}

export interface ChampionMetaRow {
  champion_id: number;
  name: string;
  icon_url: string;
  role: string;
  role_share?: number;
  games: number;
  win_rate: number;
  pick_rate: number;
  kda: number;
  blindability: number | null;
  counter_risk_pct: number | null;
  true_spread_pct: number | null;
  centrality: number;
  cluster_name: string;
  scaling_archetype: string;
  scaling_slope: number;
  scaling_sparkline: number[];
  mastery_delta: number | null;
}

export interface ItemWPA {
  item_id: number;
  name: string;
  icon_url: string;
  games: number;
  pick_rate: number;
  wpa: number;
  wpa_raw: number;
  initial_wp?: number;
  ci95: number;
  win_rate: number;
}

export interface ItemSlotRow {
  slot_index: number;
  slot_label: string;
  total_games: number;
  items: ItemWPA[];
}

export type RuneStatus = "strong" | "weak" | "neutral" | "low_sample";

export interface RuneNodeStat {
  id: number;
  name: string;
  icon_url: string;
  games: number;
  pick_rate: number;
  win_rate: number;
  wpa: number;
  status: RuneStatus;
}

export interface RuneTreeGrid {
  id: number;
  name: string;
  icon_url: string;
  games: number;
  pick_rate: number;
  win_rate: number;
  wpa: number;
  status: RuneStatus;
  slots: RuneNodeStat[][];
}

export interface StatShardRow {
  label: string;
  items: RuneNodeStat[];
}

export interface RuneWPA {
  id: number;
  name: string;
  icon_url?: string;
  games: number;
  pick_rate: number;
  wpa: number;
}

export interface ScalingPoint {
  minute: number;
  power_per_min: number;
  causal_lift: number;
  raw_length_delta: number | null;
  avg_level?: number;
  games: number;
}

export interface LevelScalingPoint {
  level: number;
  power_per_min: number;
  avg_minute?: number;
  games: number;
}

export interface PairRow {
  champion_id: number;
  name: string;
  icon_url: string;
  games: number;
  win_rate: number;
  expected_wr?: number;
  raw_delta: number;
  delta: number;
}

export interface RoleDistributionRow {
  role: string;
  role_share?: number;
  games: number;
  pick_share: number;
  win_rate: number;
}

export interface OfflaneRoleCounters {
  role: string;
  matchups: PairRow[];
}

export interface ChampionDetailResponse {
  champion: {
    id: number;
    key: string;
    name: string;
    title: string;
    icon_url: string;
    role: string;
    games: number;
    win_rate: number;
    pick_rate: number;
    kda: number;
    blindability: number | null;
    counter_risk_pct: number | null;
    true_spread_pct: number | null;
    role_spreads: Record<string, number>;
    centrality: number;
    cluster_name: string;
    fiedler: number;
    mastery_delta: number | null;
    scaling_archetype: string;
  };
  role_distribution: RoleDistributionRow[];
  context: string;
  item_slots: ItemSlotRow[];
  runes: {
    keystones: RuneWPA[];
    secondary_trees: RuneWPA[];
    primary_trees: RuneTreeGrid[];
    secondary_trees_grid: RuneTreeGrid[];
    stat_shard_grid: StatShardRow[];
  };
  scaling: {
    archetype: string;
    slope: number;
    points: ScalingPoint[];
    level_points?: LevelScalingPoint[];
  };
  mastery: {
    floor_wr: number | null;
    ceiling_wr: number | null;
    mastery_delta: number | null;
    buckets: { bucket: string; games: number; win_rate: number }[];
  };
  synergies: PairRow[];
  counters_strong: PairRow[];
  counters_weak: PairRow[];
  offlane_counters?: OfflaneRoleCounters[];
}

export interface SpectralNode {
  champion_id: number;
  name: string;
  icon_url: string;
  role: string;
  roles?: string[];
  games: number;
  win_rate: number;
  cluster_id: number;
  cluster_name: string;
  fiedler: number;
  dim3: number;
  centrality: number;
  blindability: number | null;
}

export interface SpectralResponse {
  nodes: SpectralNode[];
  clusters: { cluster_id: number; name: string; size: number; avg_wr: number; champions: string[] }[];
}

export interface DraftRecommendation {
  champion_id: number;
  name: string;
  icon_url: string;
  role: string;
  cluster_name: string;
  win_rate: number;
  blindability: number | null;
  centrality: number;
  synergy_score: number;
  counter_score: number;
  comp_fit_score: number;
  blind_bonus: number;
  total_score: number;
}

const CLIENT_CACHE_TTL_MS = 120_000;
const SESSION_CACHE_TTL_MS = 900_000;
const CLIENT_CACHE_MAX = 100;
const SESSION_PREFIX = "lml_cache:";
const getCache = new Map<string, { expiresAt: number; data: unknown }>();
const inFlightGets = new Map<string, Promise<unknown>>();

export function readSessionCache<T>(path: string): T | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(`${SESSION_PREFIX}${path}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ts?: number; data?: unknown };
    if (typeof parsed.ts !== "number" || Date.now() - parsed.ts > SESSION_CACHE_TTL_MS) {
      window.sessionStorage.removeItem(`${SESSION_PREFIX}${path}`);
      return null;
    }
    return parsed.data as T;
  } catch {
    return null;
  }
}

function writeSessionCache(path: string, data: unknown): void {
  if (typeof window === "undefined") return;
  if (!path.startsWith("/api/v1/meta") && path !== "/api/v1/filters/metadata") return;
  try {
    window.sessionStorage.setItem(`${SESSION_PREFIX}${path}`, JSON.stringify({ ts: Date.now(), data }));
  } catch {
    // Ignore storage quota / privacy mode errors
  }
}

function readClientCache<T>(key: string): { hit: true; value: T } | { hit: false } {
  const entry = getCache.get(key);
  if (!entry) return { hit: false };
  if (Date.now() >= entry.expiresAt) {
    getCache.delete(key);
    return { hit: false };
  }
  getCache.delete(key);
  getCache.set(key, entry);
  return { hit: true, value: entry.data as T };
}

function writeClientCache(key: string, data: unknown): void {
  if (getCache.has(key)) getCache.delete(key);
  getCache.set(key, { expiresAt: Date.now() + CLIENT_CACHE_TTL_MS, data });
  if (getCache.size > CLIENT_CACHE_MAX) {
    const oldest = getCache.keys().next().value;
    if (oldest !== undefined) getCache.delete(oldest);
  }
  writeSessionCache(key, data);
}

async function rawFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/")) {
    window.location.href = "/login";
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const isCacheableGet =
    path.startsWith("/api/v1/") && (!init || !init.method || init.method.toUpperCase() === "GET");
  if (!isCacheableGet) return rawFetchJson<T>(path, init);

  const cached = readClientCache<T>(path);
  if (cached.hit) return cached.value;

  const existing = inFlightGets.get(path);
  if (existing) return existing as Promise<T>;

  const promise = rawFetchJson<T>(path, init)
    .then((data) => {
      writeClientCache(path, data);
      return data;
    })
    .finally(() => {
      inFlightGets.delete(path);
    });
  inFlightGets.set(path, promise);
  return promise;
}

export function buildQuery(params: Record<string, string | number | undefined>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  });
  const q = sp.toString();
  return q ? `?${q}` : "";
}
