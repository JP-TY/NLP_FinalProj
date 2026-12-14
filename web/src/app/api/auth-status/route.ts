import { NextResponse } from "next/server";
import { annotationToken } from "@/lib/auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  const required = Boolean(annotationToken()) || process.env.VERCEL_ENV === "production";
  return NextResponse.json({ write_auth_required: required });
}
