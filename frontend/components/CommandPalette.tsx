"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { LayoutGrid, Network, Search, Swords } from "lucide-react";
import { RoleIcon } from "@/components/RoleIcon";
import {
  apiFetch,
  buildQuery,
  cancelPrefetch,
  ChampionMetaRow,
  readSessionCache,
  schedulePrefetch,
} from "@/lib/api";
import { useFilters } from "@/lib/filters";
import { formatRole } from "@/lib/labels";

type PaletteItem =
  | { kind: "page"; id: string; label: string; hint: string; href: string; prefetchPath?: string; icon: "grid" | "swords" | "network" }
  | { kind: "role"; id: string; label: string; hint: string; role: string }
  | { kind: "champ"; id: string; label: string; hint: string; champId: number; iconUrl: string; role: string };

const PAGE_ITEMS: PaletteItem[] = [
  { kind: "page", id: "nav-meta", label: "Champions Table", hint: "G C", href: "/", icon: "grid" },
  { kind: "page", id: "nav-spectral", label: "Draft Builder & Team Comps", hint: "G D", href: "/spectral", prefetchPath: "/api/v1/spectral", icon: "network" },
  { kind: "page", id: "nav-matchups", label: "Head-to-Head Matchups", hint: "G M", href: "/matchups/54/24", prefetchPath: "/api/v1/matchups/54/24", icon: "swords" },
];

const ROLE_ITEMS: PaletteItem[] = [
  { kind: "role", id: "role-ALL", label: "Filter: All Roles", hint: "Role", role: "ALL" },
  { kind: "role", id: "role-TOP", label: "Filter: Top", hint: "Role", role: "TOP" },
  { kind: "role", id: "role-JUNGLE", label: "Filter: Jungle", hint: "Role", role: "JUNGLE" },
  { kind: "role", id: "role-MID", label: "Filter: Mid", hint: "Role", role: "MID" },
  { kind: "role", id: "role-BOT", label: "Filter: Bot", hint: "Role", role: "BOT" },
  { kind: "role", id: "role-SUPPORT", label: "Filter: Support", hint: "Role", role: "SUPPORT" },
];

function renderPageIcon(icon: "grid" | "swords" | "network") {
  switch (icon) {
    case "grid":
      return <LayoutGrid className="h-4 w-4 text-zinc-400" />;
    case "swords":
      return <Swords className="h-4 w-4 text-zinc-400" />;
    case "network":
      return <Network className="h-4 w-4 text-zinc-400" />;
    default: {
      const _exhaustive: never = icon;
      return _exhaustive;
    }
  }
}

function renderItemIcon(item: PaletteItem) {
  switch (item.kind) {
    case "page":
      return (
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/[0.05] ring-1 ring-white/[0.08]">
          {renderPageIcon(item.icon)}
        </span>
      );
    case "role":
      return (
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-white/[0.05] ring-1 ring-white/[0.08]">
          <RoleIcon role={item.role} size={16} />
        </span>
      );
    case "champ":
      return item.iconUrl ? (
        <img
          src={item.iconUrl}
          alt={item.label}
          width={28}
          height={28}
          className="h-7 w-7 shrink-0 rounded-lg object-cover ring-1 ring-white/10"
        />
      ) : (
        <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#141824] text-[10px] font-semibold text-zinc-400">
          {item.label.slice(0, 2)}
        </span>
      );
    default: {
      const _exhaustive: never = item;
      return _exhaustive;
    }
  }
}

function buildPaletteItems(champions: ChampionMetaRow[], query: string): PaletteItem[] {
  const term = query.trim().toLowerCase();
  const champItems: PaletteItem[] = champions.map((c) => ({
    kind: "champ",
    id: `champ-${c.champion_id}`,
    label: c.name,
    hint: `${formatRole(c.role)} · ${c.win_rate.toFixed(1)}% WR`,
    champId: c.champion_id,
    iconUrl: c.icon_url,
    role: c.role,
  }));
  if (!term) {
    return [...PAGE_ITEMS, ...ROLE_ITEMS.slice(0, 6), ...champItems.slice(0, 8)];
  }
  const matches = (item: PaletteItem) =>
    item.label.toLowerCase().includes(term) || item.hint.toLowerCase().includes(term);
  const champs = champItems.filter(matches).sort((a, b) => {
    const aStarts = a.label.toLowerCase().startsWith(term) ? 0 : 1;
    const bStarts = b.label.toLowerCase().startsWith(term) ? 0 : 1;
    return aStarts - bStarts;
  });
  return [...champs.slice(0, 10), ...PAGE_ITEMS.filter(matches), ...ROLE_ITEMS.filter(matches)];
}

export function openCommandPalette(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("lml:open-palette"));
  }
}

export function CommandPalette() {
  const router = useRouter();
  const pathname = usePathname();
  const { filters, setFilters } = useFilters();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [champions, setChampions] = useState<ChampionMetaRow[]>([]);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const metaQuery = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
    role: "ALL",
  });

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        if (pathname === "/login") return;
        e.preventDefault();
        setOpen((prev) => !prev);
      } else if (e.key === "Escape") {
        setOpen(false);
      }
    };
    const onCustomOpen = () => {
      if (pathname !== "/login") setOpen(true);
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("lml:open-palette", onCustomOpen);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("lml:open-palette", onCustomOpen);
    };
  }, [pathname]);

  useEffect(() => {
    if (!open) return;
    let active = true;
    const path = `/api/v1/meta${metaQuery}`;
    const snap = readSessionCache<{ champions: ChampionMetaRow[] }>(path);
    if (snap) {
      void Promise.resolve().then(() => {
        if (active) setChampions(snap.champions);
      });
    }
    apiFetch<{ champions: ChampionMetaRow[] }>(path, undefined, { background: true })
      .then((res) => {
        if (active) setChampions(res.champions);
      })
      .catch(() => {});
    const timer = setTimeout(() => inputRef.current?.focus(), 20);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [open, metaQuery]);

  const items = useMemo(() => buildPaletteItems(champions, query), [champions, query]);
  const safeIndex = items.length === 0 ? 0 : Math.min(selectedIndex, items.length - 1);

  const runItem = (item: PaletteItem) => {
    setOpen(false);
    setQuery("");
    switch (item.kind) {
      case "page":
        router.push(item.href);
        return;
      case "role":
        setFilters((prev) => ({ ...prev, role: item.role }));
        return;
      case "champ":
        router.push(`/champions/${item.champId}?role=${encodeURIComponent(item.role)}`);
        return;
      default: {
        const _exhaustive: never = item;
        return _exhaustive;
      }
    }
  };

  const prefetchItem = (item: PaletteItem) => {
    if (item.kind === "champ") {
      const champQ = buildQuery({
        start_date: filters.startDate,
        end_date: filters.endDate,
        tier: filters.tier,
        region: filters.region,
        role: item.role,
      });
      schedulePrefetch(`/api/v1/champions/${item.champId}${champQ}`, 80);
    } else if (item.kind === "page" && item.prefetchPath) {
      schedulePrefetch(`${item.prefetchPath}${metaQuery}`, 80);
    }
  };

  const handleInputKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIndex((i) => (items.length === 0 ? 0 : (i + 1) % items.length));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIndex((i) => (items.length === 0 ? 0 : (i - 1 + items.length) % items.length));
    } else if (e.key === "Enter" && items[safeIndex]) {
      e.preventDefault();
      runItem(items[safeIndex]);
    }
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/65 px-4 pt-[12vh] backdrop-blur-sm"
      onClick={() => setOpen(false)}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Quick navigation"
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-lg overflow-hidden rounded-2xl border border-white/[0.12] bg-[#0e1118] shadow-2xl shadow-black/80"
      >
        <div className="flex items-center gap-3 border-b border-white/[0.07] px-4 py-3">
          <Search className="h-4 w-4 shrink-0 text-zinc-500" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            onKeyDown={handleInputKey}
            placeholder="Jump to champion, page, or role…"
            className="w-full bg-transparent text-sm text-zinc-100 placeholder-zinc-500 outline-none"
          />
          <kbd className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
            ESC
          </kbd>
        </div>

        <div className="max-h-[360px] overflow-y-auto p-2">
          {items.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500">No matches found.</div>
          ) : (
            items.map((item, idx) => {
              const active = idx === safeIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => runItem(item)}
                  onMouseEnter={() => {
                    setSelectedIndex(idx);
                    prefetchItem(item);
                  }}
                  onMouseLeave={cancelPrefetch}
                  className={`flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2 text-left text-sm transition-colors cursor-pointer ${
                    active ? "bg-emerald-500/15 text-white" : "text-zinc-300 hover:bg-white/[0.04]"
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    {renderItemIcon(item)}
                    <span className="truncate font-medium">{item.label}</span>
                  </span>
                  <span className="shrink-0 font-mono text-[11px] text-zinc-500">{item.hint}</span>
                </button>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
