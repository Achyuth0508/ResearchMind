import { DocumentLibrary } from "@/components/document-library";

export default function DocumentsPage() {
  return (
    <div>
      <p className="text-sm font-semibold uppercase tracking-wider text-moss">Your library</p>
      <h1 className="mt-2 text-3xl font-bold text-ink">Documents</h1>
      <p className="mb-7 mt-2 text-slate-600">Upload, view, and manage your research PDFs.</p>
      <DocumentLibrary />
    </div>
  );
}
