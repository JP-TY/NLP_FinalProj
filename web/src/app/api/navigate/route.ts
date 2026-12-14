import { NextRequest, NextResponse } from "next/server";
import { isRole } from "@/lib/schema";
import { listIds, nextId } from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const role = req.nextUrl.searchParams.get("role") || "a";
  const filter = req.nextUrl.searchParams.get("filter") || "unlabeled";
  const current = req.nextUrl.searchParams.get("current") || null;
  const direction = Number(req.nextUrl.searchParams.get("direction") || "1");
  if (!isRole(role)) {
    return NextResponse.json({ error: "invalid role" }, { status: 400 });
  }
  const ids = await listIds(role, filter);
  const nxt = nextId(ids, current, direction);
  if (!nxt) return NextResponse.json({ id: null, done: true });
  return NextResponse.json({ id: nxt, done: false });
}
