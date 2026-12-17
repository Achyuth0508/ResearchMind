"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { errorMessage, getProfile } from "@/lib/api";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";

export const PROFILE_UPDATED_EVENT = "researchmind:profile-updated";

const navItems = [
  { href: "/dashboard", label: "Overview" },
  { href: "/projects", label: "Projects" },
  { href: "/documents", label: "Documents" },
  { href: "/research", label: "Research" },
  { href: "/discover", label: "Discover" },
  { href: "/settings", label: "Settings" },
];

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [accountName, setAccountName] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    async function loadAccount() {
      try {
        const profile = await getProfile();
        setAccountName(profile.display_name || profile.email || "");
      } catch {
        // Fall back to the Supabase session if the profile endpoint is unavailable.
        try {
          const { data, error: authError } = await createSupabaseBrowserClient().auth.getUser();
          if (authError) throw authError;
          setAccountName(data.user?.email || "");
        } catch (cause) {
          setError(errorMessage(cause, "Could not load account."));
        }
      }
    }
    void loadAccount();
    const onUpdate = (event: Event) => {
      const detail = (event as CustomEvent<string>).detail;
      if (detail) setAccountName(detail);
    };
    window.addEventListener(PROFILE_UPDATED_EVENT, onUpdate);
    return () => window.removeEventListener(PROFILE_UPDATED_EVENT, onUpdate);
  }, []);

  async function signOut() {
    setError("");
    try {
      const { error: signOutError } = await createSupabaseBrowserClient().auth.signOut();
      if (signOutError) throw signOutError;
      router.replace("/login");
      router.refresh();
    } catch (cause) {
      setError(`Could not sign out: ${errorMessage(cause, "Unknown error.")}`);
    }
  }

  return (
    <div className="min-h-screen bg-paper">
      <header className="sticky top-0 z-20 border-b border-line/80 bg-white/85 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-3">
          <Link href="/dashboard" className="flex items-center gap-2.5 font-display text-base font-bold text-ink">
            <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-ink text-xs font-bold text-white">R</span>
            ResearchMind
          </Link>
          <nav aria-label="Main" className="order-last -mx-1 flex w-full gap-1 overflow-x-auto text-sm md:order-none md:mx-0 md:w-auto">
            {navItems.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={`whitespace-nowrap rounded-lg px-3 py-2 font-medium transition-colors ${
                    active ? "bg-ink text-white shadow-sm" : "text-slate-600 hover:bg-paper hover:text-ink"
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>
          <div className="flex items-center gap-3 text-sm">
            <span className="hidden items-center gap-2 sm:flex" title={accountName}>
              {accountName && (
                <span aria-hidden className="flex h-7 w-7 items-center justify-center rounded-full bg-moss/15 text-xs font-semibold uppercase text-moss">
                  {accountName.slice(0, 1)}
                </span>
              )}
              <span className="max-w-48 truncate text-slate-600">{accountName}</span>
            </span>
            <button onClick={signOut} className="rounded-lg border border-line px-3 py-2 font-medium transition hover:border-moss/40 hover:bg-paper">
              Sign out
            </button>
          </div>
        </div>
      </header>
      {error && (
        <div className="mx-auto max-w-6xl px-5 pt-4">
          <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">{error}</p>
        </div>
      )}
      <main className="mx-auto max-w-6xl px-5 py-8 sm:py-10">{children}</main>
    </div>
  );
}
