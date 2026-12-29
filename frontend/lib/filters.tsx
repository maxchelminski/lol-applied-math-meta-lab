"use client";

import React, { createContext, useContext, useState } from "react";

export interface FilterState {
  startDate: string;
  endDate: string;
  tier: string;
  region: string;
  role: string;
}

interface FilterContextValue {
  filters: FilterState;
  setFilters: React.Dispatch<React.SetStateAction<FilterState>>;
  applyPresetDays: (days: number) => void;
}

export const DATA_START_DATE = "2026-12-28";

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function defaultRange(days = 60): { startDate: string; endDate: string } {
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - days);
  const rawStart = isoDate(start);
  const rawEnd = isoDate(end);
  return {
    startDate: rawStart < DATA_START_DATE ? DATA_START_DATE : rawStart,
    endDate: rawEnd < DATA_START_DATE ? DATA_START_DATE : rawEnd,
  };
}

const FilterContext = createContext<FilterContextValue | null>(null);

export function FilterProvider({ children }: { children: React.ReactNode }) {
  const initial = defaultRange(60);
  const [filters, setFilters] = useState<FilterState>({
    startDate: initial.startDate,
    endDate: initial.endDate,
    tier: "ALL",
    region: "ALL",
    role: "ALL",
  });

  const applyPresetDays = (days: number) => {
    const r = defaultRange(days);
    setFilters((prev) => ({ ...prev, startDate: r.startDate, endDate: r.endDate }));
  };

  return (
    <FilterContext.Provider value={{ filters, setFilters, applyPresetDays }}>
      {children}
    </FilterContext.Provider>
  );
}

export function useFilters() {
  const ctx = useContext(FilterContext);
  if (!ctx) throw new Error("useFilters must be used inside FilterProvider");
  return ctx;
}
