"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LayoutGrid, LogOut, Network, Search, Swords } from "lucide-react";
import { useFilters } from "@/lib/filters";
import { apiFetch, buildQuery, cancelPrefetch, clearClientCaches, schedulePrefetch } from "@/lib/api";
import { BrandIcon } from "@/components/BrandIcon";
import { openCommandPalette } from "@/components/CommandPalette";
import { DateRangePicker } from "@/components/DateRangePicker";
import { RankSelector } from "@/components/RankSelector";
import { RoleIcon } from "@/components/RoleIcon";
import { SelectMenu } from "@/components/SelectMenu";

const REGION_OPTIONS = [
  { value: "ALL", label: "All Regions" },
  { value: "na1", label: "NA" },
  { value: "euw1", label: "EUW" },
  { value: "kr", label: "KR" },
  { value: "vn2", label: "VN" },
  { value: "oc1", label: "OCE" },
];

const ROLES: { value: string; label: string }[] = [
  { value: "ALL", label: "All Roles" },
  { value: "TOP", label: "Top" },
  { value: "JUNGLE", label: "Jungle" },
  { value: "MID", label: "Mid" },
  { value: "BOT", label: "Bot" },
  { value: "SUPPORT", label: "Support" },
];

export interface FilterBarProps {
  showRole?: boolean;
}

export function FilterBar({ showRole = true }: FilterBarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { filters, minDate, maxDate, setFilters } = useFilters();

  const handleLogout = async () => {
    clearClientCaches();
    await apiFetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    router.push("/login");
  };

  const sharedQuery = buildQuery({
    start_date: filters.startDate,
    end_date: filters.endDate,
    tier: filters.tier,
    region: filters.region,
  });

  const navTab = (
    href: string,
    label: string,
    Icon: React.ComponentType<{ className?: string }>,
    active: boolean,
    prefetchPath?: string
  ) => (
    <Link
      href={href}
      onMouseEnter={prefetchPath ? () => schedulePrefetch(prefetchPath, 100) : undefined}
      onMouseLeave={prefetchPath ? cancelPrefetch : undefined}
      onTouchStart={prefetchPath ? () => schedulePrefetch(prefetchPath, 0) : undefined}
      className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-[13px] font-medium transition-all ${
        active
          ? "bg-white/[0.1] text-white shadow-sm ring-1 ring-white/[0.12]"
          : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100"
      }`}
    >
      <Icon className="h-3.5 w-3.5" />
      <span>{label}</span>
    </Link>
  );

  return (
    <header className="sticky top-0 z-40 border-b border-white/[0.06] bg-[#07090e]/85 backdrop-blur-xl">
      <div className="mx-auto max-w-[1360px] px-5 sm:px-8">
        {/* Top bar */}
        <div className="flex h-14 items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2.5">
            <BrandIcon size={28} className="shrink-0 rounded-lg shadow-[0_0_16px_rgba(16,185,129,0.2)]" />
            <span className="text-[15px] font-semibold tracking-tight text-white">
              League Meta Lab
            </span>
          </Link>

          <nav className="hidden items-center gap-1 rounded-full bg-white/[0.03] p-1 ring-1 ring-white/[0.06] md:flex">
            {navTab(
              "/",
              "Champions",
              LayoutGrid,
              pathname === "/" || pathname.startsWith("/champions"),
              `/api/v1/meta${buildQuery({
                start_date: filters.startDate,
                end_date: filters.endDate,
                tier: filters.tier,
                region: filters.region,
                role: filters.role,
              })}`
            )}
            {navTab(
              "/matchups/54/24",
              "Matchups",
              Swords,
              pathname.startsWith("/matchups"),
              `/api/v1/matchups/54/24${sharedQuery}`
            )}
            {navTab(
              "/spectral",
              "Spectral & Draft",
              Network,
              pathname.startsWith("/spectral"),
              `/api/v1/spectral${sharedQuery}`
            )}
          </nav>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={openCommandPalette}
              title="Quick jump (Ctrl+K / ⌘K)"
              className="inline-flex items-center gap-2 rounded-lg bg-white/[0.03] px-2.5 py-1.5 text-xs text-zinc-400 ring-1 ring-white/[0.08] transition-all hover:bg-white/[0.07] hover:text-zinc-100 cursor-pointer"
            >
              <Search className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Jump…</span>
              <kbd className="rounded bg-white/[0.07] px-1.5 py-0.5 font-mono text-[10px] text-zinc-300">
                Ctrl K
              </kbd>
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 rounded-lg bg-white/[0.02] px-3 py-1.5 text-xs font-medium text-zinc-400 ring-1 ring-white/[0.07] transition-all hover:bg-white/[0.06] hover:text-zinc-100 cursor-pointer"
              title="Sign out"
            >
              <LogOut className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Sign out</span>
            </button>
          </div>
        </div>

        {/* Mobile navigation */}
        <nav className="flex items-center gap-1 overflow-x-auto pb-2.5 md:hidden">
          {navTab(
            "/",
            "Champions",
            LayoutGrid,
            pathname === "/" || pathname.startsWith("/champions")
          )}
          {navTab(
            "/matchups/54/24",
            "Matchups",
            Swords,
            pathname.startsWith("/matchups")
          )}
          {navTab(
            "/spectral",
            "Draft",
            Network,
            pathname.startsWith("/spectral")
          )}
        </nav>

        {/* Filter strip */}
        <div className="flex flex-wrap items-center gap-2 pb-3">
          {showRole && (
            <div className="inline-flex items-center rounded-lg bg-[#0e1118] p-0.5 gap-0.5 ring-1 ring-white/[0.08]">
              {ROLES.map((role) => {
                const active = filters.role === role.value;
                return (
                  <button
                    key={role.value}
                    type="button"
                    title={role.label}
                    aria-label={role.label}
                    aria-pressed={active}
                    onClick={() =>
                      setFilters((prev) => ({ ...prev, role: role.value }))
                    }
                    className={`flex h-8 w-8 items-center justify-center rounded-md transition-all cursor-pointer ${
                      active
                        ? "bg-emerald-500/15 ring-1 ring-emerald-400/50 shadow-[0_0_10px_rgba(52,211,153,0.16)]"
                        : "hover:bg-white/[0.06]"
                    }`}
                  >
                    <RoleIcon
                      role={role.value}
                      size={18}
                      className={active ? "opacity-100 brightness-125" : "opacity-50 hover:opacity-85"}
                    />
                  </button>
                );
              })}
            </div>
          )}

          <DateRangePicker
            startDate={filters.startDate || minDate || ""}
            endDate={filters.endDate || maxDate || ""}
            minDate={minDate ?? undefined}
            maxDate={maxDate ?? undefined}
            onChange={(startDate, endDate) =>
              setFilters((prev) => ({ ...prev, startDate, endDate }))
            }
          />

          <RankSelector
            value={filters.tier}
            onChange={(tier) => setFilters((prev) => ({ ...prev, tier }))}
          />

          <SelectMenu
            value={filters.region}
            options={REGION_OPTIONS}
            onChange={(region) => setFilters((prev) => ({ ...prev, region }))}
            className="min-w-[116px]"
          />
        </div>
      </div>
    </header>
  );
}
