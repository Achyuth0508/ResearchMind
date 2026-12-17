"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { DocumentLibrary } from "@/components/document-library";
import { EmptyState, ErrorMessage, formatDate, LoadingMessage } from "@/components/ui";
import { errorMessage, listDocuments, listNotes, listProjects, Project } from "@/lib/api";

type Stats = { papers: number | null; projects: number | null; notes: number | null };

export default function DashboardPage() {
  const [stats, setStats] = useState<Stats>({ papers: null, projects: null, notes: null });
  const [projects, setProjects] = useState<Project[]>([]);
  const [loadingProjects, setLoadingProjects] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    listDocuments()
      .then((items) => setStats((current) => ({ ...current, papers: items.length })))
      .catch((cause: unknown) => setError(errorMessage(cause, "Could not load your library.")));
    listProjects()
      .then((items) => {
        setProjects(items);
        setStats((current) => ({ ...current, projects: items.length }));
      })
      .catch((cause: unknown) => setError(errorMessage(cause, "Could not load projects.")))
      .finally(() => setLoadingProjects(false));
    listNotes()
      .then((items) => setStats((current) => ({ ...current, notes: items.length })))
      .catch(() => undefined);
  }, []);

  const cards = [
    { label: "Papers in your library", value: stats.papers, href: "/documents" },
    { label: "Research projects", value: stats.projects, href: "/projects" },
    { label: "Notes captured", value: stats.notes, href: "/projects" },
  ];

  return (
    <div>
      <p className="text-sm font-semibold uppercase tracking-wider text-moss">Your workspace</p>
      <h1 className="mt-2 text-3xl font-bold text-ink">Welcome back</h1>
      <p className="mt-2 text-slate-600">Your projects, papers and notes at a glance.</p>
      <ErrorMessage message={error} className="mt-6" />

      <div className="mt-8 grid gap-4 sm:grid-cols-3">
        {cards.map((card) => (
          <Link key={card.label} href={card.href} className="group rounded-2xl border border-line bg-white p-6 shadow-card transition hover:-translate-y-0.5 hover:border-moss/40 hover:shadow-lift">
            <p className="text-sm text-slate-500">{card.label}</p>
            <p className="mt-2 flex items-end justify-between font-display text-4xl font-semibold text-ink">
              {card.value === null ? "—" : card.value}
              <span aria-hidden className="mb-1 font-sans text-base text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-moss">→</span>
            </p>
          </Link>
        ))}
      </div>

      <div className="mt-4 grid gap-4 md:grid-cols-3">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-ink p-6 text-white">
          <div>
            <p className="font-semibold">Start a research project</p>
            <p className="mt-1 text-sm text-white/70">Group papers and notes around a question.</p>
          </div>
          <Link href="/projects" className="rounded-lg bg-white px-3 py-2 text-sm font-semibold text-ink">New project</Link>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-moss p-6 text-white">
          <div>
            <p className="font-semibold">Have a paper to add?</p>
            <p className="mt-1 text-sm text-white/80">Upload a PDF to your private library.</p>
          </div>
          <Link href="/documents" className="rounded-lg bg-white px-3 py-2 text-sm font-semibold text-ink">Add PDF</Link>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-white p-6 shadow-card">
          <div>
            <p className="font-semibold text-ink">Ask your papers</p>
            <p className="mt-1 text-sm text-slate-500">Cited, verified answers.</p>
          </div>
          <Link href="/research" className="rounded-lg bg-ink px-3 py-2 text-sm font-semibold text-white transition hover:bg-moss">Ask</Link>
        </div>
      </div>

      <div className="mt-10 grid gap-10 lg:grid-cols-2">
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-xl font-semibold text-ink">Recent projects</h2>
            <Link href="/projects" className="text-sm font-semibold text-moss hover:underline">View all</Link>
          </div>
          <div className="mt-3">
            {loadingProjects ? (
              <LoadingMessage label="Loading projects..." />
            ) : projects.length === 0 ? (
              <EmptyState title="No projects yet" body="Create one to start organizing your research." />
            ) : (
              <ul className="divide-y divide-line overflow-hidden rounded-2xl border border-line bg-white shadow-card">
                {projects.slice(0, 5).map((project) => (
                  <li key={project.id}>
                    <Link href={`/projects/${project.id}`} className="flex items-center justify-between gap-4 px-5 py-4 hover:bg-paper">
                      <span className="min-w-0">
                        <span className="block truncate font-medium text-ink">{project.name}</span>
                        <span className="mt-1 block text-xs text-slate-500">Updated {formatDate(project.updated_at)}</span>
                      </span>
                      <span className="shrink-0 rounded-full bg-moss/10 px-2.5 py-0.5 text-xs font-medium text-moss">
                        {project.document_count} {project.document_count === 1 ? "paper" : "papers"}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
        <section>
          <div className="flex items-center justify-between">
            <h2 className="text-xl font-semibold text-ink">Recent papers</h2>
            <Link href="/documents" className="text-sm font-semibold text-moss hover:underline">View all</Link>
          </div>
          <div className="mt-3"><DocumentLibrary compact /></div>
        </section>
      </div>
    </div>
  );
}
