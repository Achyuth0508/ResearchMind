"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";

import { createNote, deleteNote, errorMessage, listNotes, Note, updateNote } from "@/lib/api";
import { buttonPrimary, buttonSecondary, ConfirmButton, ErrorMessage, SuccessMessage } from "@/components/ui";

const MAX_NOTE = 20000;

export function NotesPanel({ projectId, documentId, title = "Notes" }: { projectId?: string; documentId?: string; title?: string }) {
  const [notes, setNotes] = useState<Note[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [draft, setDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setNotes(await listNotes({ project_id: projectId, document_id: documentId }));
    } catch (cause) {
      setError(errorMessage(cause, "Could not load notes."));
    } finally {
      setLoading(false);
    }
  }, [projectId, documentId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    setError("");
    setNotice("");
    const content = draft.trim();
    if (!content) return setError("Write something before saving the note.");
    if (content.length > MAX_NOTE) return setError(`Notes can be at most ${MAX_NOTE} characters.`);
    setSaving(true);
    try {
      const note = await createNote({ content, project_id: projectId ?? null, document_id: documentId ?? null });
      setNotes((current) => [note, ...current]);
      setDraft("");
      setNotice("Note saved.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not save note."));
    } finally {
      setSaving(false);
    }
  }

  async function onSaveEdit(noteId: string) {
    setError("");
    setNotice("");
    const content = editText.trim();
    if (!content) return setError("A note cannot be empty.");
    if (content.length > MAX_NOTE) return setError(`Notes can be at most ${MAX_NOTE} characters.`);
    setSaving(true);
    try {
      const updated = await updateNote(noteId, content);
      setNotes((current) => current.map((note) => (note.id === noteId ? updated : note)));
      setEditingId(null);
      setNotice("Note updated.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not update note."));
    } finally {
      setSaving(false);
    }
  }

  async function onDelete(noteId: string) {
    setError("");
    setNotice("");
    try {
      await deleteNote(noteId);
      setNotes((current) => current.filter((note) => note.id !== noteId));
      setNotice("Note deleted.");
    } catch (cause) {
      setError(errorMessage(cause, "Could not delete note."));
    }
  }

  const fieldId = `note-${projectId ?? ""}-${documentId ?? ""}`;
  return (
    <div>
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      <form method="post" onSubmit={onCreate} className="mt-3">
        <label htmlFor={fieldId} className="sr-only">New note</label>
        <textarea
          id={fieldId}
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={MAX_NOTE}
          rows={3}
          placeholder="Capture an idea, quote, or question..."
          className="field resize-y text-sm"
        />
        <div className="mt-2 flex justify-end">
          <button disabled={saving || !draft.trim()} className={buttonPrimary}>{saving ? "Saving..." : "Add note"}</button>
        </div>
      </form>
      <ErrorMessage message={error} className="mt-3" />
      <SuccessMessage message={notice} className="mt-3" />
      {loading ? (
        <p role="status" className="mt-3 text-sm text-slate-500">Loading notes...</p>
      ) : notes.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">No notes yet.</p>
      ) : (
        <ul className="mt-3 space-y-3">
          {notes.map((note) => (
            <li key={note.id} className="rounded-xl border border-line bg-paper/60 p-4">
              {editingId === note.id ? (
                <div>
                  <label htmlFor={`edit-${note.id}`} className="sr-only">Edit note</label>
                  <textarea id={`edit-${note.id}`} value={editText} onChange={(event) => setEditText(event.target.value)} maxLength={MAX_NOTE} rows={4} className="field resize-y text-sm" />
                  <div className="mt-2 flex justify-end gap-2">
                    <button type="button" onClick={() => setEditingId(null)} className={buttonSecondary}>Cancel</button>
                    <button type="button" disabled={saving} onClick={() => void onSaveEdit(note.id)} className={buttonPrimary}>{saving ? "Saving..." : "Save"}</button>
                  </div>
                </div>
              ) : (
                <>
                  <p className="whitespace-pre-wrap text-sm text-ink">{note.content}</p>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs text-slate-500">
                      {new Date(note.updated_at).toLocaleString()}
                      {note.updated_at !== note.created_at && " (edited)"}
                    </span>
                    <span className="flex gap-1">
                      <button type="button" onClick={() => { setEditingId(note.id); setEditText(note.content); }} className="rounded-lg px-3 py-1.5 text-sm font-medium text-moss hover:bg-white">
                        Edit
                      </button>
                      <ConfirmButton label="Delete" prompt="Delete this note?" confirmLabel="Delete" onConfirm={() => onDelete(note.id)} className="rounded-lg px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50" />
                    </span>
                  </div>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
