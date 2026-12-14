import { NextRequest, NextResponse } from "next/server";
import { requireAnnotationToken } from "@/lib/auth";
import { VALID_LABELS, isRole } from "@/lib/schema";
import {
  KeyError,
  getMergedRows,
  listIds,
  nextId,
  setLabel,
  statsFromRows,
} from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(req: NextRequest) {
  const auth = requireAnnotationToken(req);
  if (!auth.ok) {
    return NextResponse.json({ error: auth.error }, { status: auth.status });
  }

  const data = (await req.json().catch(() => ({}))) as {
    id?: string;
    role?: string;
    label?: string | null;
    advance?: boolean;
    filter?: string;
  };

  const recordId = data.id;
  const role = data.role || "a";
  const label = data.label ?? null;
  const advance = data.advance !== false;
  const filter = data.filter || "unlabeled";

  if (!recordId) {
    return NextResponse.json({ error: "id required" }, { status: 400 });
  }
  if (!isRole(role)) {
    return NextResponse.json({ error: "invalid role" }, { status: 400 });
  }
  if (
    label !== null &&
    label !== "" &&
    !(VALID_LABELS as readonly string[]).includes(label)
  ) {
    return NextResponse.json({ error: "invalid label" }, { status: 400 });
  }

  try {
    const row = await setLabel(recordId, role, label || null);
    let nxt: string | null = null;
    if (advance) {
      const ids = await listIds(role, filter);
      nxt = nextId(ids, recordId, 1);
      if (!nxt && filter === "unlabeled") {
        const remaining = await listIds(role, filter);
        nxt = remaining[0] ?? null;
      }
    }
    const rows = await getMergedRows();
    return NextResponse.json({
      record: row,
      stats: statsFromRows(rows),
      next_id: nxt,
    });
  } catch (err) {
    if (err instanceof KeyError) {
      return NextResponse.json({ error: "not found" }, { status: 404 });
    }
    return NextResponse.json(
      { error: err instanceof Error ? err.message : "error" },
      { status: 400 }
    );
  }
}
