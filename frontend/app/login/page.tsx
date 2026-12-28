"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, Lock } from "lucide-react";
import { BrandIcon } from "@/components/BrandIcon";

export default function LoginPage() {
  const router = useRouter();
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ password }),
      });
      if (!res.ok) {
        if (res.status === 401) {
          setError("Incorrect passphrase. Please try again.");
        } else {
          setError(`API server error (HTTP ${res.status}). Check backend service.`);
        }
        return;
      }
      router.push("/");
    } catch {
      setError("Could not reach the API server. Make sure uvicorn is running on :8000.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="min-h-screen flex items-center justify-center px-5 bg-[#07090e] relative overflow-hidden">
      <div className="pointer-events-none absolute -top-44 left-1/2 -translate-x-1/2 w-[680px] h-[380px] rounded-full bg-emerald-500/[0.09] blur-[130px]" />
      <div className="pointer-events-none absolute -bottom-48 left-1/2 -translate-x-1/2 w-[520px] h-[280px] rounded-full bg-indigo-500/[0.05] blur-[120px]" />

      <div className="relative w-full max-w-[380px] surface-card p-8 border border-white/[0.07] bg-[#0e1118] shadow-[0_24px_64px_rgba(0,0,0,0.65)]">
        <div className="flex items-center gap-3 mb-2.5">
          <BrandIcon size={34} className="shrink-0 rounded-lg shadow-[0_0_18px_rgba(16,185,129,0.22)]" />
          <h1 className="text-lg font-semibold text-white tracking-tight">League Meta Lab</h1>
        </div>
        <p className="text-[13px] text-zinc-400 mb-7 leading-relaxed">
          Private research dashboard for WPA, causal scaling, blindability, and spectral draft analysis.
        </p>

        <form onSubmit={onSubmit} className="space-y-4">
          <div className="relative">
            <Lock className="w-4 h-4 text-zinc-500 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter passphrase"
              autoFocus
              className="w-full rounded-xl border border-white/[0.08] bg-[#07090e] pl-10 pr-4 py-2.5 text-sm text-white placeholder-zinc-500 outline-none focus:border-emerald-400/60 focus:ring-2 focus:ring-emerald-400/15 transition-all"
            />
          </div>

          {error && (
            <div className="rounded-lg bg-rose-500/10 border border-rose-500/20 px-3 py-2 text-xs text-rose-300">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading || !password}
            className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-emerald-400 hover:bg-emerald-300 disabled:opacity-40 disabled:hover:bg-emerald-400 text-zinc-950 font-semibold text-sm py-2.5 transition-all cursor-pointer"
          >
            <span>{loading ? "Verifying…" : "Continue"}</span>
            {!loading && <ArrowRight className="w-4 h-4" />}
          </button>
        </form>
      </div>
    </main>
  );
}
