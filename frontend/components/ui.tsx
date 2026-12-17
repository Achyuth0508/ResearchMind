"use client";

import { useState } from "react";

import { errorMessage, getDownloadUrl } from "@/lib/api";

export function ErrorMessage({ message, className = "" }: { message: string; className?: string }) {
  if (!message) return null;
  return <p role="alert" className={`rounded-xl bg-red-50 p-3 text-sm text-red-800 ${className}`}>{message}</p>;
}

export function SuccessMessage({ message, className = "" }: { message: string; className?: string }) {
  if (!message) return null;
  return <p role="status" className={`rounded-xl bg-green-50 p-3 text-sm text-green-800 ${className}`}>{message}</p>;
}

export function LoadingMessage({ label }: { label: string }) {
  return <p role="status" className="py-8 text-sm text-slate-500">{label}</p>;
}

export function EmptyState({ title, body, children }: { title: string; body?: string; children?: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-dashed border-line bg-white/70 p-10 text-center">
      <p className="font-display text-lg text-ink">{title}</p>
      {body && <p className="mt-1 text-sm text-slate-500">{body}</p>}
      {children && <div className="mt-4">{children}</div>}
    </div>
  );
}

/** Inline two-step confirmation: replaces window.confirm. */
export function ConfirmButton({
  label,
  confirmLabel = "Confirm",
  prompt,
  onConfirm,
  className = "rounded-lg px-3 py-2 text-sm font-medium text-red-700 hover:bg-red-50",
}: {
  label: string;
  confirmLabel?: string;
  prompt: string;
  onConfirm: () => Promise<void> | void;
  className?: string;
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!asking) {
    return <button type="button" onClick={() => setAsking(true)} className={className}>{label}</button>;
  }
  return (
    <span role="group" aria-label={prompt} className="inline-flex flex-wrap items-center gap-2 rounded-lg bg-red-50 px-2 py-1 text-sm">
      <span className="text-red-800">{prompt}</span>
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await onConfirm();
          } finally {
            setBusy(false);
            setAsking(false);
          }
        }}
        className="rounded-md bg-red-700 px-2.5 py-1 font-semibold text-white hover:bg-red-800 disabled:opacity-60"
      >
        {busy ? "Working..." : confirmLabel}
      </button>
      <button type="button" disabled={busy} onClick={() => setAsking(false)} className="rounded-md px-2.5 py-1 font-medium text-slate-700 hover:bg-white">
        Cancel
      </button>
    </span>
  );
}

export function prettySize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDate(value: string) {
  return new Date(value).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

/** Opens a signed download URL in a new tab; returns an error message or "". */
export async function openDocument(documentId: string): Promise<string> {
  const windowRef = window.open("about:blank", "_blank");
  if (!windowRef) return "Allow pop-ups to open the document download.";
  try {
    const result = await getDownloadUrl(documentId);
    windowRef.opener = null;
    windowRef.location.href = result.url;
    return "";
  } catch (cause) {
    windowRef.close();
    return errorMessage(cause, "Could not download document.");
  }
}

export const buttonPrimary =
  "rounded-xl bg-ink px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:-translate-y-px hover:bg-moss hover:shadow-card active:translate-y-0 disabled:pointer-events-none disabled:opacity-60";
export const buttonSecondary =
  "rounded-lg border border-line bg-white px-3 py-2 text-sm font-medium text-ink transition hover:border-moss/40 hover:bg-paper disabled:opacity-60";
