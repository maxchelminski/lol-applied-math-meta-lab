"""Spectral Graph Theory draft topology & recommender.

Upgraded from E:/~Projects/league-spectral-topology/src/analysis.py:
  - Uses Empirical Bayes regularized synergy matrix instead of unshrunk raw lift
  - Builds symmetric k-NN graph (k=6) to suppress weak noise edges
  - Computes Symmetric Normalized Laplacian: L_sym = I - D^-1/2 A D^-1/2
  - Extracts Fiedler vector (v1), 3D spectral embedding (v1, v2, v3), K-Means archetypes,
    Eigenvector Centrality (recursive synergy), and Generalist/Specialist spectral distance
  - Adds a Draft Fit Recommender combining synergy, counter delta, spectral cohesion, and blindability
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy.linalg import eigh
from sklearn.cluster import KMeans

from app.ddragon import ddragon


def _describe_cluster(cluster_idx: int) -> str:
    """Clean short label for a K-Means spectral cluster."""
    return f"Archetype {cluster_idx + 1}"


def compute_spectral_topology(
    synergy_df: pd.DataFrame,
    counters_df: pd.DataFrame,
    participants_df: pd.DataFrame,
    blindability_map: dict[int, float] | None = None,
    k_neighbors: int = 6,
) -> dict[str, Any]:
    if synergy_df.empty:
        return {
            "nodes": [],
            "clusters": [],
            "cluster_matrix": [],
            "fiedler_extremes": {"negative": [], "positive": []},
        }

    # Build symmetric adjacency matrix from regularized synergy deltas
    # Collapse across role pairs if multiple role combinations exist for (champ_a, champ_b)
    syn_agg = synergy_df.groupby(["champ_a", "champ_b"], as_index=False)["shrunk_delta"].mean()
    piv = syn_agg.pivot(index="champ_a", columns="champ_b", values="shrunk_delta")
    all_champs = sorted(set(piv.index.tolist()) | set(piv.columns.tolist()))
    if len(all_champs) < 4:
        return {
            "nodes": [],
            "clusters": [],
            "cluster_matrix": [],
            "fiedler_extremes": {"negative": [], "positive": []},
        }

    adj_df = piv.reindex(index=all_champs, columns=all_champs).fillna(0.0)
    adj_df = 0.5 * (adj_df + adj_df.T)
    raw_vals = adj_df.to_numpy(copy=True)
    np.fill_diagonal(raw_vals, 0.0)

    # Shift to non-negative weights for k-NN Laplacian construction
    k = min(k_neighbors, len(all_champs) - 1)
    adj_knn = np.zeros_like(raw_vals)
    for i in range(len(all_champs)):
        row = raw_vals[i]
        top_idx = np.argsort(row)[-k:]
        for j in top_idx:
            if row[j] > -0.05:
                adj_knn[i, j] = max(0.0005, row[j] + 0.05)
    adj_knn = np.maximum(adj_knn, adj_knn.T)

    # Symmetric Normalized Laplacian: L_sym = I - D^-1/2 * A * D^-1/2
    deg = np.sum(adj_knn, axis=1)
    with np.errstate(divide="ignore"):
        d_inv_sqrt = np.where(deg > 0, np.power(deg, -0.5), 0.0)
    D_inv = np.diag(d_inv_sqrt)
    L_sym = np.eye(len(all_champs)) - D_inv @ adj_knn @ D_inv

    _, evecs = eigh(L_sym)
    x_fiedler = evecs[:, 1]
    y_dim3 = evecs[:, 2] if evecs.shape[1] > 2 else np.zeros(len(all_champs))
    z_dim4 = evecs[:, 3] if evecs.shape[1] > 3 else np.zeros(len(all_champs))

    # K-Means clustering on spectral embedding
    n_clusters = min(6, max(2, len(all_champs) // 6))
    emb_dim = min(5, evecs.shape[1] - 1)
    X_spec = evecs[:, 1: emb_dim + 1]
    kmeans = KMeans(n_clusters=n_clusters, random_state=5, n_init=10)
    labels = kmeans.fit_predict(X_spec)

    # Eigenvector centrality on non-negative synergy adjacency matrix
    _, evecs_A = eigh(adj_knn)
    centrality_raw = np.abs(evecs_A[:, -1])
    if centrality_raw.max() > 0:
        centrality_norm = (centrality_raw / centrality_raw.max()) * 100.0
    else:
        centrality_norm = centrality_raw

    # Versatility distance from spectral origin
    distances = np.sqrt(x_fiedler ** 2 + y_dim3 ** 2)

    # Games / WR / Primary role per champion
    games_map: dict[int, int] = {}
    wr_map: dict[int, float] = {}
    role_map: dict[int, str] = {}
    if not participants_df.empty:
        pg = participants_df.groupby("champion_id", as_index=False).agg(games=("win", "count"), wins=("win", "sum"))
        for _, r in pg.iterrows():
            cid = int(r["champion_id"])
            games_map[cid] = int(r["games"])
            wr_map[cid] = round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 2)
        rm = (
            participants_df.groupby(["champion_id", "role"], as_index=False)["win"]
            .count()
            .sort_values("win", ascending=False)
            .drop_duplicates("champion_id")
        )
        for _, r in rm.iterrows():
            role_map[int(r["champion_id"])] = str(r["role"])

    # Assign clean short labels to clusters ordered along the Fiedler axis
    cluster_fiedler: dict[int, list[float]] = {}
    for idx, cid in enumerate(all_champs):
        cl = int(labels[idx])
        cluster_fiedler.setdefault(cl, []).append(float(x_fiedler[idx]))
    ordered_cls = sorted(cluster_fiedler.keys(), key=lambda c: float(np.mean(cluster_fiedler[c])))
    cluster_name_map = {
        cl: _describe_cluster(rank_idx)
        for rank_idx, cl in enumerate(ordered_cls)
    }

    nodes: list[dict[str, Any]] = []
    cluster_of: dict[int, int] = {}
    for idx, cid in enumerate(all_champs):
        cid_i = int(cid)
        cl = int(labels[idx])
        cluster_of[cid_i] = cl
        meta = ddragon.get_champion(cid_i)
        nodes.append({
            "champion_id": cid_i,
            "name": meta["name"],
            "icon_url": meta["icon_url"],
            "role": role_map.get(cid_i, "MID"),
            "games": games_map.get(cid_i, 0),
            "win_rate": wr_map.get(cid_i, 50.0),
            "cluster_id": cl,
            "cluster_name": cluster_name_map[cl],
            "fiedler": round(float(x_fiedler[idx]), 4),
            "dim3": round(float(y_dim3[idx]), 4),
            "dim4": round(float(z_dim4[idx]), 4),
            "centrality": round(float(centrality_norm[idx]), 1),
            "versatility_distance": round(float(distances[idx]), 4),
            "blindability": (blindability_map or {}).get(cid_i, 50.0),
        })

    # Cluster summary list (ordered along Fiedler axis)
    clusters_out: list[dict[str, Any]] = []
    for cl in ordered_cls:
        members = [n for n in nodes if n["cluster_id"] == cl]
        clusters_out.append({
            "cluster_id": cl,
            "name": cluster_name_map[cl],
            "size": len(members),
            "avg_wr": round(float(np.mean([m["win_rate"] for m in members])), 2) if members else 50.0,
            "champions": [m["name"] for m in sorted(members, key=lambda x: x["centrality"], reverse=True)[:8]],
        })

    # Cluster vs Cluster win-rate matrix
    cluster_matrix: list[dict[str, Any]] = []
    if not counters_df.empty:
        cdf = counters_df.copy()
        cdf["cluster_a"] = cdf["champ_a"].map(cluster_of)
        cdf["cluster_b"] = cdf["champ_b"].map(cluster_of)
        cdf = cdf.dropna(subset=["cluster_a", "cluster_b"])
        cdf = cdf[cdf["cluster_a"] != cdf["cluster_b"]]
        cg = cdf.groupby(["cluster_a", "cluster_b"], as_index=False).agg(games=("games", "sum"), wins=("wins", "sum"))
        for _, r in cg.iterrows():
            ca, cb = int(r["cluster_a"]), int(r["cluster_b"])
            cluster_matrix.append({
                "cluster_a": ca,
                "cluster_b": cb,
                "win_rate": round(float(r["wins"]) / max(1, int(r["games"])) * 100.0, 1),
                "games": int(r["games"]),
            })

    sorted_fiedler = sorted(nodes, key=lambda x: x["fiedler"])
    return {
        "nodes": nodes,
        "clusters": clusters_out,
        "cluster_matrix": cluster_matrix,
        "fiedler_extremes": {
            "negative": sorted_fiedler[:8],
            "positive": list(reversed(sorted_fiedler[-8:])),
        },
    }


def recommend_draft_picks(
    allies: list[int],
    enemies: list[int],
    target_role: str | None,
    topology: dict[str, Any],
    synergy_df: pd.DataFrame,
    counters_df: pd.DataFrame,
    top_n: int = 8,
) -> list[dict[str, Any]]:
    """Rank candidate picks combining synergy, counter delta, spectral fit, and blindability."""
    nodes = topology.get("nodes", [])
    if not nodes:
        return []

    taken = set(allies) | set(enemies)
    syn_map: dict[tuple[int, int], float] = {}
    if not synergy_df.empty:
        for _, r in synergy_df.iterrows():
            syn_map[(int(r["champ_a"]), int(r["champ_b"]))] = float(r["shrunk_delta"]) * 100.0

    ctr_map: dict[tuple[int, int], float] = {}
    if not counters_df.empty:
        for _, r in counters_df.iterrows():
            ctr_map[(int(r["champ_a"]), int(r["champ_b"]))] = float(r["shrunk_delta"]) * 100.0

    node_by_id = {n["champion_id"]: n for n in nodes}
    ally_coords = [
        (node_by_id[a]["fiedler"], node_by_id[a]["dim3"])
        for a in allies
        if a in node_by_id
    ]

    recs: list[dict[str, Any]] = []
    for n in nodes:
        cid = n["champion_id"]
        if cid in taken:
            continue
        if target_role and target_role.upper() != "ALL" and n["role"].upper() != target_role.upper():
            continue

        syn_score = float(np.mean([syn_map.get((cid, a), 0.0) for a in allies])) if allies else 0.0
        ctr_score = float(np.mean([ctr_map.get((cid, e), 0.0) for e in enemies])) if enemies else 0.0

        # Spectral cohesion bonus: closer to allies' centroid in Laplacian embedding
        if ally_coords:
            cx = float(np.mean([p[0] for p in ally_coords]))
            cy = float(np.mean([p[1] for p in ally_coords]))
            dist = float(np.sqrt((n["fiedler"] - cx) ** 2 + (n["dim3"] - cy) ** 2))
            spectral_fit = float(np.clip(2.0 - dist * 4.5, -1.5, 2.0))
        else:
            spectral_fit = (n["centrality"] - 50.0) / 40.0

        blind_bonus = (n["blindability"] - 50.0) / 35.0 if len(enemies) < 3 else 0.0
        total_score = syn_score * 1.15 + ctr_score * 1.35 + spectral_fit * 0.6 + blind_bonus * 0.4

        recs.append({
            "champion_id": cid,
            "name": n["name"],
            "icon_url": n["icon_url"],
            "role": n["role"],
            "cluster_name": n["cluster_name"],
            "win_rate": n["win_rate"],
            "blindability": n["blindability"],
            "centrality": n["centrality"],
            "synergy_score": round(syn_score, 2),
            "counter_score": round(ctr_score, 2),
            "spectral_fit": round(spectral_fit, 2),
            "total_score": round(total_score, 2),
        })

    recs.sort(key=lambda x: x["total_score"], reverse=True)
    return recs[:top_n]
