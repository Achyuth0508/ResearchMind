"use client";

import { createBrowserClient } from "@supabase/ssr";

export function createSupabaseBrowserClient() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const anonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
  if (!url || !anonKey || url.includes("YOUR_") || anonKey.includes("YOUR_")) {
    throw new Error("Supabase frontend configuration is missing. Set the NEXT_PUBLIC variables.");
  }
  return createBrowserClient(url, anonKey);
}
