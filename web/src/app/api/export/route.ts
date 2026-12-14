import { NextRequest, NextResponse } from "next/server";
import { requireAnnotationToken } from "@/lib/auth";
import { getMergedRows, rowsToCsv } from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: NextRequest) {
  const auth = requireAnnotationToken(req);
  if (!auth.ok) {
    return NextResponse.json({ error: auth.error }, { status: auth.status });
  }
  const rows = await getMergedRows();
  const csv = rowsToCsv(rows);
  return new NextResponse(csv, {
    headers: {
      "Content-Type": "text/csv; charset=utf-8",
      "Content-Disposition":
        'attachment; filename="reddit_for_annotation.csv"',
      "Cache-Control": "no-store",
    },
  });
}
