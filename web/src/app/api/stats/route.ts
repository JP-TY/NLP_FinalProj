import { NextResponse } from "next/server";
import { getMergedRows, statsFromRows } from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  const rows = await getMergedRows();
  return NextResponse.json(statsFromRows(rows));
}
