"use client";

import { useState } from "react";
import { assertNever, RuneNodeStat, RuneStatus, RuneTreeGrid, StatShardRow } from "@/lib/api";

const TREE_ACCENTS: Record<number, string> = {
  8000: "#c8aa6e", // Precision
  8100: "#dc4a5a", // Domination
  8200: "#818cf8", // Sorcery
  8300: "#38bdf8", // Inspiration
  8400: "#34d399", // Resolve
};

function treeAccent(treeId: number): string {
  return TREE_ACCENTS[treeId] ?? "#a1a1aa";
}

function statusRingClass(status: RuneStatus): string {
  switch (status) {
    case "strong":
      return "ring-2 ring-emerald-400/75 shadow-[0_0_12px_rgba(52,211,153,0.28)]";
    case "weak":
      return "ring-2 ring-rose-400/65";
    case "neutral":
      return "ring-1 ring-white/25";
    case "low_sample":
      return "ring-1 ring-white/[0.08] grayscale opacity-35";
    default:
      return assertNever(status);
  }
}

function statusWpaClass(status: RuneStatus, wpa: number): string {
  switch (status) {
    case "strong":
      return "text-emerald-400 font-semibold";
    case "weak":
      return "text-rose-400 font-semibold";
    case "neutral":
      return wpa >= 0 ? "text-emerald-300/80" : "text-rose-300/80";
    case "low_sample":
      return "text-zinc-600";
    default:
      return assertNever(status);
  }
}

function formatWpa(wpa: number): string {
  return `${wpa >= 0 ? "+" : ""}${wpa.toFixed(1)}%`;
}

function runeTooltip(node: RuneNodeStat): string {
  if (node.games === 0) return `${node.name} · No games in selected filter`;
  return `${node.name} · ${node.win_rate.toFixed(1)}% WR (${formatWpa(node.wpa)} vs avg) · ${node.pick_rate.toFixed(1)}% pick (${node.games.toLocaleString()} games)`;
}

function pickTopTreeId(trees: RuneTreeGrid[], excludeId?: number): number {
  const candidates = excludeId === undefined ? trees : trees.filter((t) => t.id !== excludeId);
  if (candidates.length === 0) return trees[0]?.id ?? 0;
  let best = candidates[0]!;
  for (const t of candidates) {
    if (t.games > best.games) best = t;
  }
  return best.id;
}

function TreeSelectorBar({
  trees,
  selectedId,
  disabledId,
  onSelect,
}: {
  trees: RuneTreeGrid[];
  selectedId: number;
  disabledId?: number;
  onSelect: (id: number) => void;
}) {
  return (
    <div className="grid grid-cols-5 gap-1.5">
      {trees.map((tree) => {
        const isSelected = tree.id === selectedId;
        const isDisabled = tree.id === disabledId;
        const isEmpty = tree.games === 0;
        const accent = treeAccent(tree.id);
        return (
          <button
            key={tree.id}
            type="button"
            disabled={isDisabled}
            title={runeTooltip(tree)}
            onClick={() => onSelect(tree.id)}
            style={isSelected ? { borderColor: accent, boxShadow: `0 0 12px ${accent}33` } : undefined}
            className={`flex flex-col items-center gap-1 rounded-xl border px-1.5 py-2 transition-all ${
              isDisabled
                ? "border-white/[0.04] bg-white/[0.01] opacity-25 cursor-not-allowed"
                : isSelected
                  ? "bg-white/[0.07] cursor-pointer"
                  : isEmpty
                    ? "border-white/[0.05] bg-[#07090e] opacity-45 hover:opacity-75 cursor-pointer"
                    : "border-white/[0.07] bg-[#07090e] hover:bg-white/[0.05] cursor-pointer"
            }`}
          >
            {tree.icon_url ? (
              <img src={tree.icon_url} alt={tree.name} className="w-6 h-6 object-contain" />
            ) : (
              <span className="w-6 h-6 rounded-full bg-white/[0.08] flex items-center justify-center text-[10px] font-semibold text-zinc-200">
                {tree.name.slice(0, 1)}
              </span>
            )}
            <span className="text-[10px] font-mono tabular-nums text-zinc-400">
              {tree.pick_rate.toFixed(0)}%
            </span>
          </button>
        );
      })}
    </div>
  );
}

function RuneIconNode({ node, sizePx }: { node: RuneNodeStat; sizePx: number }) {
  const isLow = node.status === "low_sample";
  return (
    <div
      title={runeTooltip(node)}
      className="flex flex-col items-center gap-1 min-w-0 select-none"
    >
      <div
        style={{ width: sizePx, height: sizePx }}
        className={`rounded-full bg-[#07090e] flex items-center justify-center overflow-hidden transition-all ${statusRingClass(node.status)}`}
      >
        {node.icon_url ? (
          <img
            src={node.icon_url}
            alt={node.name}
            style={{ width: sizePx - 2, height: sizePx - 2 }}
            className="object-contain"
          />
        ) : (
          <span className="text-[10px] font-semibold text-zinc-300">{node.name.slice(0, 2)}</span>
        )}
      </div>
      <span className={`text-[11px] font-mono tabular-nums leading-none ${statusWpaClass(node.status, node.wpa)}`}>
        {isLow ? "—" : formatWpa(node.wpa)}
      </span>
      <span className={`text-[10px] font-mono tabular-nums leading-none ${isLow ? "text-zinc-600" : "text-zinc-400"}`}>
        {node.games > 0 ? `${node.pick_rate.toFixed(0)}%` : "0%"}
      </span>
    </div>
  );
}

function TreeHeader({ label, tree }: { label: string; tree: RuneTreeGrid | undefined }) {
  if (!tree) return null;
  const accent = treeAccent(tree.id);
  return (
    <div className="flex items-center justify-between gap-2">
      <div className="flex items-center gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">{label}</span>
        <span className="text-xs font-medium" style={{ color: accent }}>
          {tree.name}
        </span>
      </div>
      <div className="flex items-center gap-2 font-mono tabular-nums text-[11px]">
        <span className={statusWpaClass(tree.status, tree.wpa)}>
          {tree.status === "low_sample" ? "—" : formatWpa(tree.wpa)}
        </span>
        <span className="text-zinc-500">{tree.pick_rate.toFixed(1)}% pick</span>
      </div>
    </div>
  );
}

function StatShardGridView({ rows }: { rows: StatShardRow[] }) {
  return (
    <div className="pt-4 mt-2 border-t border-white/[0.06] space-y-2.5">
      <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Stat Shards</div>
      {rows.map((row) => (
        <div key={row.label} className="grid grid-cols-[64px_1fr] items-center gap-2">
          <span className="text-[11px] text-zinc-500">{row.label}</span>
          <div className="grid grid-cols-3 gap-2">
            {row.items.map((shard, idx) => (
              <RuneIconNode key={`${row.label}-${shard.id}-${idx}`} node={shard} sizePx={28} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

export function RuneTreePanel({
  champId,
  primaryTrees,
  secondaryTrees,
  statShardGrid,
}: {
  champId: number;
  primaryTrees: RuneTreeGrid[];
  secondaryTrees: RuneTreeGrid[];
  statShardGrid: StatShardRow[];
}) {
  const defaultPrimaryId = pickTopTreeId(primaryTrees);
  const defaultSecondaryId = pickTopTreeId(secondaryTrees, defaultPrimaryId);

  const [selection, setSelection] = useState<{ champId: number; primaryId: number; secondaryId: number }>({
    champId,
    primaryId: defaultPrimaryId,
    secondaryId: defaultSecondaryId,
  });

  const activePrimaryId = selection.champId === champId ? selection.primaryId : defaultPrimaryId;
  const activeSecondaryId =
    selection.champId === champId && selection.secondaryId !== activePrimaryId
      ? selection.secondaryId
      : pickTopTreeId(secondaryTrees, activePrimaryId);

  const primaryTree = primaryTrees.find((t) => t.id === activePrimaryId) ?? primaryTrees[0];
  const secondaryTree = secondaryTrees.find((t) => t.id === activeSecondaryId) ?? secondaryTrees[0];

  const handleSelectPrimary = (nextId: number) => {
    const nextSec = nextId === activeSecondaryId ? pickTopTreeId(secondaryTrees, nextId) : activeSecondaryId;
    setSelection({ champId, primaryId: nextId, secondaryId: nextSec });
  };

  const handleSelectSecondary = (nextId: number) => {
    if (nextId === activePrimaryId) return;
    setSelection({ champId, primaryId: activePrimaryId, secondaryId: nextId });
  };

  return (
    <section className="surface-card p-6 space-y-5">
      <div className="pb-4 border-b border-white/[0.07]">
        <h2 className="text-[15px] font-semibold text-white">Runes &amp; Stat Shards</h2>
        <p className="text-xs text-zinc-500 mt-0.5">
          Win-rate difference vs this champion&apos;s baseline. Select a tree to compare every rune in place.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Primary Tree */}
        <div className="rounded-xl bg-[#07090e]/60 border border-white/[0.06] p-4 space-y-4">
          <TreeHeader label="Primary" tree={primaryTree} />
          <TreeSelectorBar trees={primaryTrees} selectedId={activePrimaryId} onSelect={handleSelectPrimary} />
          {primaryTree && (
            <div className="pt-2 space-y-4">
              {primaryTree.slots.map((slot, slotIdx) => {
                const isKeystone = slotIdx === 0;
                return (
                  <div
                    key={`${primaryTree.id}-slot-${slotIdx}`}
                    className={
                      isKeystone
                        ? "flex items-start justify-center gap-4 sm:gap-6 pb-3 border-b border-white/[0.06]"
                        : "grid grid-cols-3 gap-2"
                    }
                  >
                    {slot.map((rune) => (
                      <RuneIconNode key={rune.id} node={rune} sizePx={isKeystone ? 44 : 36} />
                    ))}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Secondary Tree + Stat Shards */}
        <div className="rounded-xl bg-[#07090e]/60 border border-white/[0.06] p-4 space-y-4">
          <TreeHeader label="Secondary" tree={secondaryTree} />
          <TreeSelectorBar
            trees={secondaryTrees}
            selectedId={activeSecondaryId}
            disabledId={activePrimaryId}
            onSelect={handleSelectSecondary}
          />
          {secondaryTree && (
            <div className="pt-2 space-y-4">
              {secondaryTree.slots.map((slot, slotIdx) => (
                <div key={`${secondaryTree.id}-sec-${slotIdx}`} className="grid grid-cols-3 gap-2">
                  {slot.map((rune) => (
                    <RuneIconNode key={rune.id} node={rune} sizePx={36} />
                  ))}
                </div>
              ))}
            </div>
          )}
          {statShardGrid.length > 0 && <StatShardGridView rows={statShardGrid} />}
        </div>
      </div>

      <p className="text-[11px] text-zinc-500 pt-1">
        Glowing green = significantly above average · Bright = enough games (20+) · Dimmed = low sample
      </p>
    </section>
  );
}
