"use client";

import { FormEvent, useEffect, useState } from "react";

import { PROFILE_UPDATED_EVENT } from "@/components/dashboard-shell";
import { buttonPrimary, ErrorMessage, SuccessMessage } from "@/components/ui";
import { errorMessage, getProfile, updateProfile } from "@/lib/api";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";

export default function SettingsPage() {
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [profileLoading, setProfileLoading] = useState(true);
  const [profileBusy, setProfileBusy] = useState(false);
  const [profileError, setProfileError] = useState("");
  const [profileNotice, setProfileNotice] = useState("");
  const [message, setMessage] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    async function loadAccount() {
      try {
        const profile = await getProfile();
        setDisplayName(profile.display_name || "");
        setEmail(profile.email || "");
      } catch (error) {
        setProfileError(errorMessage(error, "Could not load profile."));
        try {
          const { data } = await createSupabaseBrowserClient().auth.getUser();
          setEmail(data.user?.email || "");
        } catch {
          // Profile error already shown.
        }
      } finally {
        setProfileLoading(false);
      }
    }
    void loadAccount();
  }, []);

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setProfileError("");
    setProfileNotice("");
    const trimmed = displayName.trim();
    if (trimmed.length > 120) return setProfileError("Display name can be at most 120 characters.");
    setProfileBusy(true);
    try {
      const profile = await updateProfile(trimmed || null);
      setDisplayName(profile.display_name || "");
      setProfileNotice("Display name saved.");
      window.dispatchEvent(new CustomEvent(PROFILE_UPDATED_EVENT, { detail: profile.display_name || profile.email || "" }));
    } catch (error) {
      setProfileError(errorMessage(error, "Could not save display name."));
    } finally {
      setProfileBusy(false);
    }
  }

  async function updatePassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setMessage("");
    setPasswordError("");
    const password = String(new FormData(form).get("password") || "");
    try {
      if (password.length < 8) throw new Error("Passwords must be at least 8 characters.");
      const { error } = await createSupabaseBrowserClient().auth.updateUser({ password });
      if (error) throw error;
      form.reset();
      setMessage("Password updated.");
    } catch (error) {
      setPasswordError(errorMessage(error, "Could not update password."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-2xl">
      <p className="text-sm font-semibold uppercase tracking-wider text-moss">Preferences</p>
      <h1 className="mt-2 text-3xl font-bold text-ink">Settings</h1>

      <section className="mt-8 rounded-2xl border border-line bg-white shadow-card p-6">
        <h2 className="font-semibold text-ink">Profile</h2>
        <p className="mt-1 text-sm text-slate-500">Signed in as {email || "loading..."}</p>
        <form method="post" onSubmit={saveProfile} className="mt-6 max-w-md">
          <label className="block text-sm font-medium text-ink">
            Display name
            <input
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              maxLength={120}
              disabled={profileLoading}
              placeholder={profileLoading ? "Loading..." : "e.g. Dr. Ada Lovelace"}
              className="field mt-2"
            />
          </label>
          <p className="mt-1 text-xs text-slate-500">Shown in the header. Leave blank to use your email.</p>
          <button disabled={profileBusy || profileLoading} className={`mt-4 ${buttonPrimary}`}>
            {profileBusy ? "Saving..." : "Save profile"}
          </button>
        </form>
        <ErrorMessage message={profileError} className="mt-4" />
        <SuccessMessage message={profileNotice} className="mt-4" />
      </section>

      <section className="mt-6 rounded-2xl border border-line bg-white shadow-card p-6">
        <h2 className="font-semibold text-ink">Password</h2>
        <form method="post" onSubmit={updatePassword} className="mt-4 max-w-md">
          <label className="block text-sm font-medium text-ink">
            Set a new password
            <input name="password" type="password" minLength={8} required autoComplete="new-password" className="field mt-2" />
          </label>
          <button disabled={busy} className={`mt-4 ${buttonPrimary}`}>
            {busy ? "Saving..." : "Update password"}
          </button>
        </form>
        <ErrorMessage message={passwordError} className="mt-4" />
        <SuccessMessage message={message} className="mt-4" />
      </section>
    </div>
  );
}
