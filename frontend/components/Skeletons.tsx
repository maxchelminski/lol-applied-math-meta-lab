"use client";

function Bar({ cls }: { cls: string }) {
  return <div className={`animate-pulse rounded-md bg-white/[0.06] ${cls}`} />;
}

export function MetaTableSkeletonRows({ count = 12 }: { count?: number }) {
  return (
    <>
      {Array.from({ length: count }).map((_, idx) => (
        <tr key={idx} className="border-b border-white/[0.04]">
          <td className="px-4 py-3">
            <div className="flex items-center gap-3 min-w-[165px]">
              <Bar cls="h-9 w-9 rounded-lg shrink-0" />
              <Bar cls="h-3.5 w-24" />
            </div>
          </td>
          <td className="px-2 py-3 text-center">
            <div className="inline-flex flex-col items-center gap-1">
              <Bar cls="h-5 w-5 rounded" />
              <Bar cls="h-2.5 w-8" />
            </div>
          </td>
          <td className="px-2.5 py-3 text-right"><Bar cls="ml-auto h-3.5 w-12" /></td>
          <td className="px-2.5 py-3 text-right"><Bar cls="ml-auto h-3.5 w-10" /></td>
          <td className="px-2.5 py-3 text-right"><Bar cls="ml-auto h-4 w-12" /></td>
          <td className="px-2.5 py-3 text-right"><Bar cls="ml-auto h-3.5 w-11" /></td>
          <td className="px-3 py-3">
            <div className="flex items-center gap-2.5">
              <Bar cls="h-5 w-16" />
              <Bar cls="h-5 w-16 rounded-md" />
            </div>
          </td>
          <td className="px-2.5 py-3 text-right"><Bar cls="ml-auto h-4 w-12" /></td>
          <td className="px-2.5 py-3 text-right"><Bar cls="ml-auto h-3.5 w-10" /></td>
          <td className="px-3 py-3 text-right"><Bar cls="ml-auto h-3.5 w-12" /></td>
        </tr>
      ))}
    </>
  );
}

export function ChampionDetailSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading champion analytics">
      <section className="surface-card p-6 sm:p-7 flex flex-col xl:flex-row xl:items-center justify-between gap-6">
        <div className="flex items-center gap-5">
          <Bar cls="h-[72px] w-[72px] rounded-2xl shrink-0" />
          <div className="space-y-2.5">
            <Bar cls="h-7 w-40" />
            <Bar cls="h-11 w-64 rounded-xl" />
            <Bar cls="h-4 w-36" />
          </div>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="rounded-xl bg-[#07090e]/75 border border-white/[0.07] px-4 py-3 min-w-[112px] space-y-2">
              <Bar cls="ml-auto h-2.5 w-14" />
              <Bar cls="ml-auto h-5 w-16" />
            </div>
          ))}
        </div>
      </section>

      <section className="space-y-2">
        <Bar cls="h-4 w-28" />
        {Array.from({ length: 4 }).map((_, row) => (
          <div key={row} className="flex overflow-hidden rounded-lg border border-white/[0.07] bg-[#0b0e15] p-2 gap-2">
            <Bar cls="h-[88px] w-[68px] shrink-0" />
            <div className="flex gap-2 overflow-hidden">
              {Array.from({ length: 10 }).map((__, col) => (
                <Bar key={col} cls="h-[88px] w-[52px] shrink-0" />
              ))}
            </div>
          </div>
        ))}
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="surface-card p-6 space-y-4">
          <Bar cls="h-4 w-40" />
          <Bar cls="h-[260px] w-full rounded-xl" />
        </div>
        <div className="surface-card p-6 space-y-4">
          <Bar cls="h-4 w-48" />
          <Bar cls="h-[260px] w-full rounded-xl" />
        </div>
      </div>
    </div>
  );
}

export function MatchupSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading matchup analysis">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="surface-card p-6 space-y-4">
          <Bar cls="h-4 w-32" />
          <Bar cls="h-[260px] w-full rounded-xl" />
        </div>
        <div className="surface-card p-6 space-y-4">
          <Bar cls="h-4 w-40" />
          <Bar cls="h-[260px] w-full rounded-xl" />
        </div>
      </div>
      <div className="space-y-2">
        {Array.from({ length: 3 }).map((_, row) => (
          <div key={row} className="flex overflow-hidden rounded-lg border border-white/[0.07] bg-[#0b0e15] p-2 gap-2">
            <Bar cls="h-[84px] w-[68px] shrink-0" />
            <div className="flex gap-2 overflow-hidden">
              {Array.from({ length: 8 }).map((__, col) => (
                <Bar key={col} cls="h-[84px] w-[52px] shrink-0" />
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function SpectralSkeleton() {
  return (
    <section className="surface-card p-6 space-y-6" aria-busy="true" aria-label="Loading draft data">
      <div className="flex items-center justify-between pb-5 border-b border-white/[0.07]">
        <div className="space-y-2">
          <Bar cls="h-5 w-36" />
          <Bar cls="h-3.5 w-72" />
        </div>
        <Bar cls="h-9 w-36 rounded-lg" />
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Bar cls="h-[188px] w-full rounded-xl" />
        <Bar cls="h-[188px] w-full rounded-xl" />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {Array.from({ length: 8 }).map((_, i) => (
          <Bar key={i} cls="h-[218px] w-full rounded-xl" />
        ))}
      </div>
    </section>
  );
}
