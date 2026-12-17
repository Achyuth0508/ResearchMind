"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";

import { createSupabaseBrowserClient } from "@/lib/supabase/client";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  // Until React hydrates, a click would natively submit the form; keep it disabled so
  // credentials can never be sent by the browser itself.
  const [hydrated, setHydrated] = useState(false);
  useEffect(() => setHydrated(true), []);
  const isRegister = mode === "register";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    const formData = new FormData(event.currentTarget);
    const email = String(formData.get("email") || "");
    const password = String(formData.get("password") || "");

    try {
      const supabase = createSupabaseBrowserClient();
      if (isRegister) {
        const displayName = String(formData.get("displayName") || "").trim();
        const { data, error } = await supabase.auth.signUp({
          email,
          password,
          options: {
            data: { display_name: displayName },
            emailRedirectTo: `${window.location.origin}/auth/callback?next=%2Fdashboard`,
          },
        });
        if (error) throw error;
        if (!data.session) {
          setMessage("Check your email to confirm your account, then sign in.");
          return;
        }
      } else {
        const { error } = await supabase.auth.signInWithPassword({ email, password });
        if (error) throw error;
      }
      const next = searchParams.get("next");
      const destination = new URL(next || "/dashboard", window.location.origin);
      router.replace(
        destination.origin === window.location.origin
          ? `${destination.pathname}${destination.search}${destination.hash}`
          : "/dashboard",
      );
      router.refresh();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  const configError = searchParams.get("error") === "configuration";
  return (
    <main className="grid min-h-screen bg-paper lg:grid-cols-[1fr_1.1fr]">
      <aside className="relative hidden overflow-hidden bg-ink p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div aria-hidden className="pointer-events-none absolute -right-24 -top-24 h-96 w-96 rounded-full bg-moss/40 blur-3xl" />
        <Link href="/" className="relative flex items-center gap-2.5 font-display text-lg font-bold">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-white text-sm font-bold text-ink">R</span>
          ResearchMind
        </Link>
        <div className="relative max-w-md">
          <p className="font-display text-4xl font-bold leading-tight">Research you can trust, one citation at a time.</p>
          <p className="mt-4 text-white/70">Every answer points to the exact paper and page, and every claim is checked against the source.</p>
          <ul className="mt-8 space-y-3 text-sm text-white/75">
            {["Answers come only from your own papers", "Quotes, numbers and statistics are checked", "Your library is private to your account"].map((item) => (
              <li key={item} className="flex items-center gap-3">
                <span className="flex h-5 w-5 items-center justify-center rounded-full bg-emerald-400/20 text-xs text-emerald-300">✓</span>
                {item}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-white/50">Your papers are never visible to other users.</p>
      </aside>
      <div className="flex items-center justify-center px-5 py-12">
      <div className="w-full max-w-md animate-fade-up">
        <Link href="/" className="font-display text-lg font-bold text-ink lg:hidden">ResearchMind</Link>
        <h1 className="mt-8 text-3xl font-bold text-ink lg:mt-0">
          {isRegister ? "Create your workspace" : "Welcome back"}
        </h1>
        <p className="mt-2 text-sm text-slate-600">
          {isRegister ? "Set up your private research library in under a minute." : "Sign in to pick up where you left off."}
        </p>
        {configError && (
          <p role="alert" className="mt-5 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
            Add your Supabase URL and anon key to frontend/.env.local before signing in.
          </p>
        )}
        {searchParams.get("error") === "callback" && (
          <p role="alert" className="mt-5 rounded-xl bg-red-50 p-3 text-sm text-red-800">
            The email confirmation link could not be verified. Request a new link and try again.
          </p>
        )}
        {message && (
          <p role="status" className="mt-5 rounded-xl bg-paper p-3 text-sm text-ink">{message}</p>
        )}
        <form method="post" onSubmit={submit} className="mt-7 space-y-4">
          {isRegister && (
            <label className="block text-sm font-medium text-ink">
              Display name
              <input name="displayName" autoComplete="name" maxLength={120} className="field mt-2" />
            </label>
          )}
          <label className="block text-sm font-medium text-ink">
            Email
            <input name="email" type="email" autoComplete="email" required className="field mt-2" />
          </label>
          <label className="block text-sm font-medium text-ink">
            Password
            <input
              name="password"
              type="password"
              autoComplete={isRegister ? "new-password" : "current-password"}
              minLength={8}
              required
              className="field mt-2"
            />
          </label>
          <button disabled={busy || !hydrated} className="w-full rounded-xl bg-ink px-4 py-3 font-semibold text-white shadow-card transition hover:bg-moss disabled:opacity-60">
            {busy ? "Please wait..." : isRegister ? "Create account" : "Sign in"}
          </button>
        </form>
        <p className="mt-6 text-center text-sm text-slate-600">
          {isRegister ? "Already have an account? " : "New to ResearchMind? "}
          <Link className="font-semibold text-moss hover:underline" href={isRegister ? "/login" : "/register"}>
            {isRegister ? "Sign in" : "Create an account"}
          </Link>
        </p>
      </div>
      </div>
    </main>
  );
}
