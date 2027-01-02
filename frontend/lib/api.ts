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
  role?: string | null;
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
    active_role?: string;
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
  anti_synergies?: PairRow[];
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
const PERSIST_CACHE_TTL_MS = 86_400_000; // 24h for instant reopen SWR
const PERSIST_CACHE_MAX = 24;
const CLIENT_CACHE_MAX = 100;
const PERSIST_PREFIX = "lml_swr_v2:";
const getCache = new Map<string, { expiresAt: number; data: unknown }>();
const inFlightGets = new Map<string, Promise<unknown>>();
const pendingListeners = new Set<(count: number) => void>();
let pendingForegroundCount = 0;

function notifyPending(delta: number): void {
  pendingForegroundCount = Math.max(0, pendingForegroundCount + delta);
  for (const listener of pendingListeners) listener(pendingForegroundCount);
}

export function subscribePendingFetches(listener: (count: number) => void): () => void {
  pendingListeners.add(listener);
  listener(pendingForegroundCount);
  return () => {
    pendingListeners.delete(listener);
  };
}

function isPersistablePath(path: string): boolean {
  return (
    path.startsWith("/api/v1/meta") ||
    path.startsWith("/api/v1/champions/") ||
    path.startsWith("/api/v1/matchups/") ||
    path.startsWith("/api/v1/spectral") ||
    path === "/api/v1/filters/metadata"
  ) && !path.includes("/items?");
}

function prunePersistedCache(): void {
  if (typeof window === "undefined") return;
  const entries: { key: string; ts: number }[] = [];
  for (let i = 0; i < window.localStorage.length; i += 1) {
    const key = window.localStorage.key(i);
    if (!key?.startsWith(PERSIST_PREFIX)) continue;
    try {
      const parsed = JSON.parse(window.localStorage.getItem(key) ?? "{}") as { ts?: number };
      entries.push({ key, ts: typeof parsed.ts === "number" ? parsed.ts : 0 });
    } catch {
      window.localStorage.removeItem(key);
    }
  }
  if (entries.length <= PERSIST_CACHE_MAX) return;
  entries.sort((a, b) => a.ts - b.ts);
  for (const item of entries.slice(0, entries.length - PERSIST_CACHE_MAX)) {
    window.localStorage.removeItem(item.key);
  }
}

export function readSessionCache<T>(path: string): T | null {
  const mem = readClientCache<T>(path);
  if (mem.hit) return mem.value;
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(`${PERSIST_PREFIX}${path}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { ts?: number; data?: unknown };
    if (typeof parsed.ts !== "number" || Date.now() - parsed.ts > PERSIST_CACHE_TTL_MS) {
      window.localStorage.removeItem(`${PERSIST_PREFIX}${path}`);
      return null;
    }
    return parsed.data as T;
  } catch {
    return null;
  }
}

function writePersistedCache(path: string, data: unknown): void {
  if (typeof window === "undefined" || !isPersistablePath(path)) return;
  try {
    window.localStorage.setItem(`${PERSIST_PREFIX}${path}`, JSON.stringify({ ts: Date.now(), data }));
    prunePersistedCache();
  } catch {
    // Ignore storage quota / privacy mode errors
  }
}

export function clearClientCaches(): void {
  getCache.clear();
  if (typeof window === "undefined") return;
  try {
    const keys: string[] = [];
    for (let i = 0; i < window.localStorage.length; i += 1) {
      const key = window.localStorage.key(i);
      if (key?.startsWith(PERSIST_PREFIX)) keys.push(key);
    }
    for (const key of keys) window.localStorage.removeItem(key);
  } catch {
    // Ignore storage errors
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
  writePersistedCache(key, data);
}

async function rawFetchJson<T>(path: string, init?: RequestInit, trackProgress = true): Promise<T> {
  if (trackProgress) notifyPending(1);
  try {
    const res = await fetch(path, {
      credentials: "include",
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
      ...init,
    });
    if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/")) {
      clearClientCaches();
      window.location.href = "/login";
      throw new Error("Unauthorized");
    }
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new Error(text || `HTTP ${res.status}`);
    }
    return (await res.json()) as T;
  } finally {
    if (trackProgress) notifyPending(-1);
  }
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit,
  opts?: { background?: boolean }
): Promise<T> {
  const isCacheableGet =
    path.startsWith("/api/v1/") && (!init || !init.method || init.method.toUpperCase() === "GET");
  const track = !(opts?.background ?? false);
  if (!isCacheableGet) return rawFetchJson<T>(path, init, track);

  const cached = readClientCache<T>(path);
  if (cached.hit) return cached.value;

  const existing = inFlightGets.get(path);
  if (existing) return existing as Promise<T>;

  const promise = rawFetchJson<T>(path, init, track)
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

let hoverPrefetchTimer: ReturnType<typeof setTimeout> | null = null;

export function schedulePrefetch(path: string, delayMs = 100): void {
  if (hoverPrefetchTimer !== null) clearTimeout(hoverPrefetchTimer);
  if (delayMs <= 0) {
    void apiFetch(path, undefined, { background: true }).catch(() => {});
    return;
  }
  hoverPrefetchTimer = setTimeout(() => {
    hoverPrefetchTimer = null;
    void apiFetch(path, undefined, { background: true }).catch(() => {});
  }, delayMs);
}

export function cancelPrefetch(): void {
  if (hoverPrefetchTimer !== null) {
    clearTimeout(hoverPrefetchTimer);
    hoverPrefetchTimer = null;
  }
}

export function buildQuery(params: Record<string, string | number | undefined>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  });
  const q = sp.toString();
  return q ? `?${q}` : "";
}
