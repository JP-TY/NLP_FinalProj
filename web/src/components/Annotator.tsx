"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Label, RecordRow, Role } from "@/lib/schema";
import { ROLE_FIELDS } from "@/lib/schema";

type Stats = {
  total: number;
  annotator_a_done: number;
  annotator_b_done: number;
  disagreements: number;
  pending_a: number;
  pending_b: number;
  pending_adjudication?: number;
  storage?: string;
};

type UndoEntry = {
  id: string;
  role: Role;
  previous: string;
};

const TOKEN_KEY = "phvp_annotation_token";

function authHeaders(token: string): HeadersInit {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function api<T>(
  path: string,
  options?: RequestInit & { token?: string }
): Promise<T> {
  const { token = "", ...rest } = options || {};
  const headers: HeadersInit = {
    "Content-Type": "application/json",
    ...authHeaders(token),
    ...(rest.headers || {}),
  };
  const res = await fetch(path, { ...rest, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error((data as { error?: string }).error || res.statusText);
  return data as T;
}

export default function Annotator() {
  const [role, setRole] = useState<Role>("b");
  const [filter, setFilter] = useState("unlabeled");
  const [showRef, setShowRef] = useState(true);
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [record, setRecord] = useState<RecordRow | null>(null);
  const [position, setPosition] = useState({ index: 0, total: 0 });
  const [stats, setStats] = useState<Stats | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [token, setToken] = useState("");
  const [tokenDraft, setTokenDraft] = useState("");
  const [authRequired, setAuthRequired] = useState(false);
  const undoStack = useRef<UndoEntry[]>([]);
  const touchStartX = useRef<number | null>(null);
  const queueGen = useRef(0);
  const busyRef = useRef(false);

  const roleField = ROLE_FIELDS[role];
  const activeLabel = record?.[roleField] || "";

  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  useEffect(() => {
    const saved = sessionStorage.getItem(TOKEN_KEY) || "";
    if (saved) {
      setToken(saved);
      setTokenDraft(saved);
    }
    api<{ write_auth_required: boolean }>("/api/auth-status")
      .then((s) => setAuthRequired(s.write_auth_required))
      .catch(() => setAuthRequired(true));
  }, []);

  const progressPct = useMemo(() => {
    if (!stats || !stats.total) return 0;
    if (role === "a") {
      return Math.round((stats.annotator_a_done / stats.total) * 100);
    }
    if (role === "b") {
      return Math.round((stats.annotator_b_done / stats.total) * 100);
    }
    const disagreements = stats.disagreements || 0;
    if (disagreements === 0) return 100;
    const pending = stats.pending_adjudication ?? 0;
    const resolved = Math.max(0, disagreements - pending);
    return Math.round((resolved / disagreements) * 100);
  }, [stats, role]);

  const loadRecord = useCallback(
    async (id: string, gen: number) => {
      const data = await api<{
        record: RecordRow;
        position: { index: number; total: number };
      }>(`/api/record/${encodeURIComponent(id)}?role=${role}&filter=${filter}`);
      if (gen !== queueGen.current) return;
      setRecord(data.record);
      setCurrentId(data.record.id);
      setPosition(data.position);
    },
    [role, filter]
  );

  const loadFirst = useCallback(
    async (gen: number) => {
      const nav = await api<{ id: string | null }>(
        `/api/navigate?role=${role}&filter=${filter}&direction=1`
      );
      if (gen !== queueGen.current) return;
      if (!nav.id) {
        setCurrentId(null);
        setRecord(null);
        setPosition({ index: 0, total: 0 });
        setStatus("Queue empty for this role/filter.");
        return;
      }
      await loadRecord(nav.id, gen);
    },
    [role, filter, loadRecord]
  );

  const refreshStats = useCallback(async (gen?: number) => {
    const s = await api<Stats>("/api/stats");
    if (gen != null && gen !== queueGen.current) return;
    setStats(s);
  }, []);

  useEffect(() => {
    const gen = ++queueGen.current;
    let cancelled = false;
    (async () => {
      try {
        setBusy(true);
        setCurrentId(null);
        setRecord(null);
        await Promise.all([refreshStats(gen), loadFirst(gen)]);
        if (!cancelled && gen === queueGen.current) setStatus("");
      } catch (err) {
        if (!cancelled && gen === queueGen.current) {
          setStatus(String(err instanceof Error ? err.message : err));
        }
      } finally {
        if (!cancelled && gen === queueGen.current) setBusy(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [role, filter, loadFirst, refreshStats]);

  const applyLabel = async (
    label: Label | "",
    { advance = true }: { advance?: boolean } = {}
  ) => {
    if (!currentId || busyRef.current) return;
    if (authRequired && !token) {
      setStatus("Enter the annotation token to save labels.");
      return;
    }
    const previous = record?.[roleField] || "";
    const labeledId = currentId;
    const labeledRole = role;
    setBusy(true);
    setStatus("Saving…");
    try {
      const data = await api<{
        record: RecordRow;
        stats: Stats;
        next_id: string | null;
      }>("/api/label", {
        method: "POST",
        token,
        body: JSON.stringify({
          id: labeledId,
          role: labeledRole,
          label,
          advance,
          filter,
        }),
      });
      undoStack.current.push({ id: labeledId, role: labeledRole, previous });
      if (undoStack.current.length > 40) undoStack.current.shift();
      setStats(data.stats);
      setStatus(label ? `Saved ${label}` : "Cleared");
      const gen = queueGen.current;
      if (advance) {
        if (data.next_id) await loadRecord(data.next_id, gen);
        else await loadFirst(gen);
      } else if (data.record && gen === queueGen.current) {
        setRecord(data.record);
      }
    } catch (err) {
      const msg = String(err instanceof Error ? err.message : err);
      setStatus(msg);
      if (/unauthorized/i.test(msg)) {
        setAuthRequired(true);
      }
    } finally {
      setBusy(false);
    }
  };

  const navigate = async (direction: number) => {
    if (busyRef.current) return;
    setBusy(true);
    const gen = queueGen.current;
    try {
      const nav = await api<{ id: string | null }>(
        `/api/navigate?role=${role}&filter=${filter}&current=${encodeURIComponent(
          currentId || ""
        )}&direction=${direction}`
      );
      if (gen !== queueGen.current) return;
      if (!nav.id) {
        setStatus(direction > 0 ? "End of queue" : "Start of queue");
        return;
      }
      await loadRecord(nav.id, gen);
      setStatus("");
    } catch (err) {
      setStatus(String(err instanceof Error ? err.message : err));
    } finally {
      setBusy(false);
    }
  };

  const undo = async () => {
    if (busyRef.current) {
      setStatus("Wait for the current save to finish");
      return;
    }
    const entry = undoStack.current.pop();
    if (!entry) {
      setStatus("Nothing to undo");
      return;
    }
    if (authRequired && !token) {
      undoStack.current.push(entry);
      setStatus("Enter the annotation token to undo.");
      return;
    }
    setBusy(true);
    setStatus("Undoing…");
    try {
      if (entry.role !== role) setRole(entry.role);
      await api("/api/label", {
        method: "POST",
        token,
        body: JSON.stringify({
          id: entry.id,
          role: entry.role,
          label: entry.previous,
          advance: false,
          filter: "all",
        }),
      });
      const gen = queueGen.current;
      await refreshStats(gen);
      await loadRecord(entry.id, gen);
      setStatus("Undone");
    } catch (err) {
      undoStack.current.push(entry);
      setStatus(String(err instanceof Error ? err.message : err));
    } finally {
      setBusy(false);
    }
  };

  const saveToken = () => {
    const next = tokenDraft.trim();
    setToken(next);
    if (next) sessionStorage.setItem(TOKEN_KEY, next);
    else sessionStorage.removeItem(TOKEN_KEY);
    setStatus(next ? "Token saved for this browser session" : "Token cleared");
  };

  const downloadExport = async () => {
    if (authRequired && !token) {
      setStatus("Enter the annotation token to export.");
      return;
    }
    try {
      const res = await fetch("/api/export", { headers: authHeaders(token) });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error((data as { error?: string }).error || res.statusText);
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "reddit_for_annotation.csv";
      a.click();
      URL.revokeObjectURL(url);
      setStatus("Export downloaded");
    } catch (err) {
      setStatus(String(err instanceof Error ? err.message : err));
    }
  };

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const tag = (ev.target as HTMLElement | null)?.tagName || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (guideOpen) {
        if (ev.key === "Escape") setGuideOpen(false);
        return;
      }
      if (ev.key === "1") applyLabel("positive");
      else if (ev.key === "2") applyLabel("neutral");
      else if (ev.key === "3") applyLabel("negative");
      else if (ev.key === "ArrowRight") navigate(1);
      else if (ev.key === "ArrowLeft") navigate(-1);
      else if (ev.key === "u" || ev.key === "U") applyLabel("", { advance: false });
      else if (ev.key === "z" && (ev.metaKey || ev.ctrlKey)) {
        ev.preventDefault();
        undo();
      } else if (ev.key === "?") setGuideOpen(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentId, role, filter, busy, record, guideOpen, token, authRequired]);

  const onTouchStart = (ev: React.TouchEvent) => {
    touchStartX.current = ev.changedTouches[0]?.clientX ?? null;
  };
  const onTouchEnd = (ev: React.TouchEvent) => {
    const start = touchStartX.current;
    touchStartX.current = null;
    if (start == null || guideOpen) return;
    const end = ev.changedTouches[0]?.clientX ?? start;
    const delta = end - start;
    if (Math.abs(delta) < 70) return;
    if (delta < 0) navigate(1);
    else navigate(-1);
  };

  return (
    <div className="mx-auto flex min-h-[100dvh] w-full max-w-lg flex-col px-4 pb-[calc(1rem+var(--safe-bottom))] pt-4">
      <header className="mb-3">
        <p
          className="m-0 text-[1.55rem] font-bold tracking-tight"
          style={{ fontFamily: "var(--font-display)" }}
        >
          PH-VP-Impeach26
        </p>
        <p className="m-0 text-sm" style={{ color: "var(--ink-soft)" }}>
          Tone labels · not political stance
        </p>
      </header>

      {authRequired ? (
        <div
          className="mb-3 rounded-xl border px-3 py-2"
          style={{ borderColor: "var(--line)", background: "rgba(255,255,255,0.65)" }}
        >
          <label className="flex flex-col gap-1 text-xs font-medium" style={{ color: "var(--ink-soft)" }}>
            Annotation token
            <div className="flex gap-2">
              <input
                type="password"
                className="min-w-0 flex-1 rounded-xl border px-3 py-2 text-sm"
                style={{ borderColor: "var(--line)" }}
                value={tokenDraft}
                onChange={(e) => setTokenDraft(e.target.value)}
                placeholder="Required to save / export"
                autoComplete="off"
              />
              <button
                type="button"
                className="rounded-xl border px-3 py-2 text-sm"
                style={{ borderColor: "var(--line)" }}
                onClick={saveToken}
              >
                Save
              </button>
            </div>
          </label>
        </div>
      ) : null}

      <div className="mb-3 grid grid-cols-2 gap-2">
        <label className="flex flex-col gap-1 text-xs font-medium" style={{ color: "var(--ink-soft)" }}>
          Annotator
          <select
            className="rounded-xl border px-3 py-2.5 text-sm"
            style={{ borderColor: "var(--line)", background: "rgba(255,255,255,0.7)" }}
            value={role}
            disabled={busy}
            onChange={(e) => setRole(e.target.value as Role)}
          >
            <option value="a">Annotator A</option>
            <option value="b">Annotator B</option>
            <option value="adjudicator">Adjudicator</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs font-medium" style={{ color: "var(--ink-soft)" }}>
          Queue
          <select
            className="rounded-xl border px-3 py-2.5 text-sm"
            style={{ borderColor: "var(--line)", background: "rgba(255,255,255,0.7)" }}
            value={filter}
            disabled={busy}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="unlabeled">Unlabeled for me</option>
            <option value="disagreements">Disagreements</option>
            <option value="labeled">Already labeled</option>
            <option value="all">All records</option>
          </select>
        </label>
      </div>

      <div className="mb-2 flex items-center justify-between gap-2 text-xs" style={{ color: "var(--ink-soft)" }}>
        <span style={{ fontFamily: "var(--font-mono)" }}>
          Queue {position.index} / {position.total}
        </span>
        <span style={{ fontFamily: "var(--font-mono)" }}>
          {role === "b"
            ? `B ${stats?.annotator_b_done ?? "—"}/${stats?.total ?? "—"}`
            : role === "a"
              ? `A ${stats?.annotator_a_done ?? "—"}/${stats?.total ?? "—"}`
              : `Adj pending ${stats?.pending_adjudication ?? "—"}`}
          {" · "}
          {progressPct}%
        </span>
      </div>
      <div className="progress-track mb-3">
        <div className="progress-fill" style={{ width: `${progressPct}%` }} />
      </div>

      <article
        className="card-enter mb-3 flex-1 rounded-2xl border bg-[rgba(255,253,248,0.92)] p-4 shadow-[0_14px_40px_rgba(20,32,28,0.1)]"
        style={{ borderColor: "var(--line)", minHeight: "42vh" }}
        onTouchStart={onTouchStart}
        onTouchEnd={onTouchEnd}
      >
        <div className="mb-3 flex flex-wrap gap-1.5 text-[11px]" style={{ color: "var(--ink-soft)" }}>
          <span className="rounded-full border px-2 py-1" style={{ borderColor: "var(--line)" }}>
            r/{record?.subreddit || "—"}
          </span>
          <span className="rounded-full border px-2 py-1" style={{ borderColor: "var(--line)" }}>
            {record?.record_type || "—"}
          </span>
          <span className="rounded-full border px-2 py-1" style={{ borderColor: "var(--line)" }}>
            score {record?.score ?? "—"}
          </span>
        </div>
        <p className="m-0 whitespace-pre-wrap break-words text-[1.08rem] leading-relaxed">
          {record?.text_clean || (busy ? "Loading…" : "Queue empty. Switch role or filter.")}
        </p>
      </article>

      {showRef && role === "b" && record?.annotator_a ? (
        <div
          className="mb-3 rounded-xl px-3 py-2 text-sm"
          style={{ background: "var(--paper-deep)", color: "var(--ink-soft)" }}
        >
          Reference A:{" "}
          <strong style={{ color: "var(--ink)" }}>{record.annotator_a}</strong>
          <span className="opacity-70"> · optional; label independently</span>
        </div>
      ) : null}

      {record?.label_suggestion ? (
        <p className="mb-3 text-xs" style={{ color: "var(--ink-soft)" }}>
          LLM hint (not gold): {record.label_suggestion}
          {record.suggestion_confidence
            ? ` · ${Number(record.suggestion_confidence).toFixed(2)}`
            : ""}
        </p>
      ) : null}

      <div className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
        <button
          type="button"
          className={`label-btn positive ${activeLabel === "positive" ? "active" : ""}`}
          disabled={busy || !currentId}
          onClick={() => applyLabel("positive")}
        >
          Positive
        </button>
        <button
          type="button"
          className={`label-btn neutral ${activeLabel === "neutral" ? "active" : ""}`}
          disabled={busy || !currentId}
          onClick={() => applyLabel("neutral")}
        >
          Neutral
        </button>
        <button
          type="button"
          className={`label-btn negative ${activeLabel === "negative" ? "active" : ""}`}
          disabled={busy || !currentId}
          onClick={() => applyLabel("negative")}
        >
          Negative
        </button>
      </div>

      <div className="mb-2 grid grid-cols-4 gap-2">
        <button
          type="button"
          className="rounded-xl border bg-[rgba(255,255,255,0.65)] px-2 py-3 text-sm"
          style={{ borderColor: "var(--line)" }}
          onClick={() => navigate(-1)}
          disabled={busy}
        >
          Prev
        </button>
        <button
          type="button"
          className="rounded-xl border bg-[rgba(255,255,255,0.65)] px-2 py-3 text-sm"
          style={{ borderColor: "var(--line)" }}
          onClick={() => navigate(1)}
          disabled={busy}
        >
          Skip
        </button>
        <button
          type="button"
          className="rounded-xl border bg-[rgba(255,255,255,0.65)] px-2 py-3 text-sm"
          style={{ borderColor: "var(--line)" }}
          onClick={() => undo()}
          disabled={busy}
        >
          Undo
        </button>
        <button
          type="button"
          className="rounded-xl border bg-[rgba(255,255,255,0.65)] px-2 py-3 text-sm"
          style={{ borderColor: "var(--line)", color: "var(--negative)" }}
          onClick={() => applyLabel("", { advance: false })}
          disabled={busy || !currentId}
        >
          Clear
        </button>
      </div>

      <div className="mb-2 flex flex-wrap items-center gap-3 text-xs" style={{ color: "var(--ink-soft)" }}>
        <label className="inline-flex items-center gap-2">
          <input
            type="checkbox"
            checked={showRef}
            onChange={(e) => setShowRef(e.target.checked)}
          />
          Show A reference
        </label>
        <button type="button" className="underline" onClick={() => setGuideOpen(true)}>
          Guide
        </button>
        <button type="button" className="underline" onClick={() => downloadExport()}>
          Export CSV
        </button>
        {stats?.storage ? (
          <span style={{ fontFamily: "var(--font-mono)" }}>{stats.storage}</span>
        ) : null}
      </div>

      <p className="m-0 min-h-[1.2em] text-sm" style={{ color: "var(--accent)" }}>
        {status}
      </p>

      {guideOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center bg-black/45 p-4 sm:items-center"
          onClick={() => setGuideOpen(false)}
        >
          <div
            className="w-full max-w-md rounded-2xl bg-[#fffdf8] p-4 shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <h2 className="mt-0" style={{ fontFamily: "var(--font-display)" }}>
              Labeling guide
            </h2>
            <p className="text-sm">
              Labels describe <strong>author tone</strong>, not support for or against
              impeachment.
            </p>
            <ul className="text-sm leading-relaxed">
              <li>
                <strong style={{ color: "var(--positive)" }}>positive</strong> — approval,
                hope, praise
              </li>
              <li>
                <strong style={{ color: "var(--neutral)" }}>neutral</strong> — factual /
                procedural
              </li>
              <li>
                <strong style={{ color: "var(--negative)" }}>negative</strong> — anger,
                criticism, sadness
              </li>
              <li>Sarcasm → implied tone (often negative)</li>
              <li>Swipe left/right to skip / go back</li>
            </ul>
            <button
              type="button"
              className="mt-2 w-full rounded-xl border px-3 py-3"
              style={{ borderColor: "var(--line)" }}
              onClick={() => setGuideOpen(false)}
            >
              Close
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
