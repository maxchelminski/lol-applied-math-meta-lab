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

const FilterContext = createContext<FilterContextValue | null>(null);

export function FilterProvider({ children }: { children: React.ReactNode }) {
  const [filters, setFilters] = useState<FilterState>({
    startDate: "",
    endDate: "",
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
        setBounds({ minDate: meta.min_date, maxDate: meta.max_date });
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const applyPresetDays = (days: number) => {
    const end = bounds.maxDate ? new Date(`${bounds.maxDate}T00:00:00Z`) : new Date();
    const start = new Date(end);
    start.setUTCDate(end.getUTCDate() - days);
    const sIso = isoDate(start);
    const eIso = isoDate(end);
    const minD = bounds.minDate;
    setFilters((prev) => ({
      ...prev,
      startDate: minD && sIso < minD ? minD : sIso,
      endDate: eIso,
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
