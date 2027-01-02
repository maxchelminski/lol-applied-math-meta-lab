"use client";

import { useEffect, useState } from "react";
import { subscribePendingFetches } from "@/lib/api";

export function TopProgressBar() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    let showTimer: ReturnType<typeof setTimeout> | null = null;
    const unsubscribe = subscribePendingFetches((count) => {
      if (count > 0) {
        if (showTimer === null) {
          showTimer = setTimeout(() => {
            showTimer = null;
            setVisible(true);
          }, 250);
        }
      } else {
        if (showTimer !== null) {
          clearTimeout(showTimer);
          showTimer = null;
        }
        setVisible(false);
      }
    });
    return () => {
      if (showTimer !== null) clearTimeout(showTimer);
      unsubscribe();
    };
  }, []);

  if (!visible) return null;

  return (
    <div
      role="progressbar"
      aria-label="Loading page data"
      className="pointer-events-none fixed inset-x-0 top-0 z-50 h-[2px] overflow-hidden bg-emerald-500/15"
    >
      <div className="topbar-indeterminate h-full w-2/5 bg-gradient-to-r from-transparent via-emerald-400 to-emerald-300 shadow-[0_0_10px_rgba(52,211,153,0.7)]" />
    </div>
  );
}
