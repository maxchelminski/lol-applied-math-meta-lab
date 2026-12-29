"use client";

import React, { createContext, useContext, useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export interface FilterState {
  startDate: string;
  endDate: string;
  tier: string;
  region: string;
  role: string;
}

interface FilterMetadataBounds {
  min_date: string | null;
  max_date: string | null;
}

interface FilterContextValue {
  filters: FilterState;
  minDate: string | null;
  maxDate: string | null;
  setFilters: React.Dispatch<React.SetStateAction<FilterState>>;
  applyPresetDays: (days: number) => void;
}

function isoDate(d: Date): string {
  return d.toISOString().slice(0, 10);
}

function defaultRange(days = 60): { startDate: string; endDate: string } {
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - days);
  return { startDate: isoDate(start), endDate: isoDate(end) };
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
  const [bounds, setBounds] = useState<{ minDate: string | null; maxDate: string | null }>({
    minDate: null,
    maxDate: null,
  });

  useEffect(() => {
    if (typeof window === "undefined" || window.location.pathname === "/login") return;
    let active = true;
    apiFetch<FilterMetadataBounds>("/api/v1/filters/metadata")
      .then((meta) => {
        if (!active) return;
        const minD = meta.min_date;
        const maxD = meta.max_date;
        setBounds({ minDate: minD, maxDate: maxD });
        setFilters((prev) => ({
          ...prev,
          startDate: minD && prev.startDate < minD ? minD : prev.startDate,
          endDate: maxD && maxD > prev.endDate ? maxD : prev.endDate,
        }));
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const applyPresetDays = (days: number) => {
    const r = defaultRange(days);
    const minD = bounds.minDate;
    const maxD = bounds.maxDate;
    setFilters((prev) => ({
      ...prev,
      startDate: minD && r.startDate < minD ? minD : r.startDate,
      endDate: maxD && maxD > r.endDate ? maxD : r.endDate,
    }));
  };

  return (
    <FilterContext.Provider
      value={{ filters, minDate: bounds.minDate, maxDate: bounds.maxDate, setFilters, applyPresetDays }}
    >
      {children}
    </FilterContext.Provider>
  );
}

export function useFilters() {
  const ctx = useContext(FilterContext);
  if (!ctx) throw new Error("useFilters must be used inside FilterProvider");
  return ctx;
}
