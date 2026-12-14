import { NextRequest, NextResponse } from "next/server";
import { isRole } from "@/lib/schema";
import { getRecord, listIds, queuePosition } from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params;
  const role = req.nextUrl.searchParams.get("role") || "a";
  const filter = req.nextUrl.searchParams.get("filter") || "unlabeled";
  if (!isRole(role)) {
    return NextResponse.json({ error: "invalid role" }, { status: 400 });
  }
  const row = await getRecord(id);
  if (!row) {
    return NextResponse.json({ error: "not found" }, { status: 404 });
  }
  const ids = await listIds(role, filter);
  return NextResponse.json({
    record: row,
    position: queuePosition(ids, id),
  });
}
