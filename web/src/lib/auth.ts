import { timingSafeEqual } from "crypto";
import { NextRequest } from "next/server";

/** When set, mutating annotation routes require this shared token. */
export function annotationToken(): string | null {
  const token = process.env.ANNOTATION_TOKEN?.trim();
  return token ? token : null;
}

export function requireAnnotationToken(
  req: NextRequest
): { ok: true } | { ok: false; status: number; error: string } {
  const expected = annotationToken();
  if (!expected) {
    // Local/dev without a token stays open; production should set ANNOTATION_TOKEN.
    if (process.env.VERCEL_ENV === "production") {
      return {
        ok: false,
        status: 503,
        error: "ANNOTATION_TOKEN is not configured on the server",
      };
    }
    return { ok: true };
  }

  const header = req.headers.get("authorization") || "";
  const bearer = header.toLowerCase().startsWith("bearer ")
    ? header.slice(7).trim()
    : "";
  const alt = (req.headers.get("x-annotation-token") || "").trim();
  const provided = bearer || alt;
  if (!provided || !tokensEqual(provided, expected)) {
    return { ok: false, status: 401, error: "unauthorized" };
  }
  return { ok: true };
}

function tokensEqual(a: string, b: string): boolean {
  const ba = Buffer.from(a);
  const bb = Buffer.from(b);
  if (ba.length !== bb.length) return false;
  return timingSafeEqual(ba, bb);
}
