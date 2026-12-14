import { NextResponse } from "next/server";
import { getMergedRows, rowsToCsv } from "@/lib/store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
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
