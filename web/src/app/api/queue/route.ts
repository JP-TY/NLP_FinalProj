import { NextRequest, NextResponse } from "next/server";
import { isRole } from "@/lib/schema";
import { listIds } from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const role = req.nextUrl.searchParams.get("role") || "a";
  const filter = req.nextUrl.searchParams.get("filter") || "unlabeled";
  if (!isRole(role)) {
    return NextResponse.json({ error: "invalid role" }, { status: 400 });
  }
  const ids = await listIds(role, filter);
  return NextResponse.json({ ids, total: ids.length });
}
