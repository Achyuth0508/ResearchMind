"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ErrorMessage, LoadingMessage } from "@/components/ui";
import { errorMessage, getDownloadUrl } from "@/lib/api";

/** In-app PDF viewer: a short-lived signed URL opened at the cited physical page (#page=N). */
function Viewer() {
  const { id } = useParams<{ id: string }>();
  const search = useSearchParams();
  const page = Math.max(1, Number.parseInt(search.get("page") ?? "1", 10) || 1);
  const quote = (search.get("quote") ?? "").slice(0, 300);
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    getDownloadUrl(id)
      .then((r) => setUrl(r.url))
      .catch((cause) => setError(errorMessage(cause, "Could not open the PDF.")));
  }, [id]);

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link href={`/documents/${id}`} className="text-sm font-semibold text-moss hover:underline">← Back to paper</Link>
        <p className="text-sm text-slate-600" role="status">Showing page {page}</p>
        {url && (
          <a href={`${url}#page=${page}`} target="_blank" rel="noopener noreferrer" className="text-sm font-semibold text-moss hover:underline">
            Open in new tab
          </a>
        )}
      </div>
      {quote && (
        <blockquote className="mt-2 border-l-2 border-moss pl-3 text-sm text-slate-700">
          Cited passage: “{quote}”
        </blockquote>
      )}
      <div className="mt-3 flex-1">
        <ErrorMessage message={error} />
        {!url && !error && <LoadingMessage label="Opening PDF…" />}
        {url && (
          <iframe
            key={page}
            title={`PDF page ${page}`}
            src={`${url}#page=${page}`}
            className="h-full min-h-[60vh] w-full rounded-xl border border-line bg-white"
          />
        )}
      </div>
    </div>
  );
}

export default function PdfViewerPage() {
  return (
    <Suspense fallback={<LoadingMessage label="Opening PDF…" />}>
      <Viewer />
    </Suspense>
  );
}
