export interface ChampionMetaRow {
  champion_id: number;
  name: string;
  icon_url: string;
  role: string;
  games: number;
  win_rate: number;
  pick_rate: number;
  kda: number;
  blindability: number;
  counter_risk_pct: number;
  true_spread_pct: number;
  centrality: number;
  cluster_name: string;
  scaling_archetype: string;
  scaling_slope: number;
  scaling_sparkline: number[];
  mastery_delta: number;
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

export interface RuneWPA {
  id: number;
  name: string;
  games: number;
  pick_rate: number;
  wpa: number;
}

export interface ScalingPoint {
  minute: number;
  power_per_min: number;
  causal_lift: number;
  raw_length_delta: number;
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
    blindability: number;
    counter_risk_pct: number;
    true_spread_pct: number;
    role_spreads: Record<string, number>;
    centrality: number;
    cluster_name: string;
    fiedler: number;
    mastery_delta: number;
    scaling_archetype: string;
  };
  context: string;
  item_slots: ItemSlotRow[];
  runes: {
    keystones: RuneWPA[];
    secondary_trees: RuneWPA[];
  };
  scaling: {
    archetype: string;
    slope: number;
    points: ScalingPoint[];
  };
  mastery: {
    floor_wr: number;
    ceiling_wr: number;
    mastery_delta: number;
    buckets: { bucket: string; games: number; win_rate: number }[];
  };
  synergies: PairRow[];
  counters_strong: PairRow[];
  counters_weak: PairRow[];
}

export interface SpectralNode {
  champion_id: number;
  name: string;
  icon_url: string;
  role: string;
  games: number;
  win_rate: number;
  cluster_id: number;
  cluster_name: string;
  fiedler: number;
  dim3: number;
  dim4: number;
  centrality: number;
  versatility_distance: number;
  blindability: number;
}

export interface SpectralResponse {
  nodes: SpectralNode[];
  clusters: { cluster_id: number; name: string; size: number; avg_wr: number; champions: string[] }[];
  cluster_matrix: { cluster_a: number; cluster_b: number; win_rate: number; games: number }[];
  fiedler_extremes: { negative: SpectralNode[]; positive: SpectralNode[] };
}

export interface DraftRecommendation {
  champion_id: number;
  name: string;
  icon_url: string;
  role: string;
  cluster_name: string;
  win_rate: number;
  blindability: number;
  centrality: number;
  synergy_score: number;
  counter_score: number;
  spectral_fit: number;
  total_score: number;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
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

export function buildQuery(params: Record<string, string | number | undefined>): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== "") sp.set(k, String(v));
  });
  const q = sp.toString();
  return q ? `?${q}` : "";
}
