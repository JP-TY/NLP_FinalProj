import { promises as fs } from "fs";
import path from "path";
import {
  BlobNotFoundError,
  del,
  get,
  list,
  put,
} from "@vercel/blob";
import {
  FIELDNAMES,
  ROLE_FIELDS,
  type LabelOverlay,
  type RecordRow,
  type Role,
  isValidLabel,
} from "./schema";

const BLOB_PREFIX = "annotation/labels/";
const LEGACY_BLOB_PATH = "annotation/labels.json";
const LOCAL_LABELS = path.join(process.cwd(), "data", "labels.json");
const SEED_PATH = path.join(process.cwd(), "data", "seed.json");

let seedCache: RecordRow[] | null = null;
let seedById: Map<string, RecordRow> | null = null;
let legacyMigrated = false;

type LabelPatch = Partial<
  Pick<RecordRow, "annotator_a" | "annotator_b" | "adjudicated_label">
>;

async function loadSeed(): Promise<RecordRow[]> {
  if (seedCache && seedById) return seedCache;
  const raw = await fs.readFile(SEED_PATH, "utf8");
  const rows = JSON.parse(raw) as RecordRow[];
  seedCache = rows;
  seedById = new Map(rows.map((r) => [r.id, r]));
  return rows;
}

function hasBlobToken(): boolean {
  return Boolean(process.env.BLOB_READ_WRITE_TOKEN);
}

function blobPathFor(id: string): string {
  return `${BLOB_PREFIX}${encodeURIComponent(id)}.json`;
}

async function readJsonBlob(pathname: string): Promise<unknown | null> {
  try {
    const result = await get(pathname, { access: "private", useCache: false });
    if (!result || result.statusCode !== 200 || !result.stream) return null;
    const text = await new Response(result.stream).text();
    if (!text) return null;
    return JSON.parse(text);
  } catch (err) {
    if (err instanceof BlobNotFoundError) return null;
    const message = err instanceof Error ? err.message : String(err);
    if (/not found|404/i.test(message)) return null;
    throw err;
  }
}

async function migrateLegacyBlobIfNeeded(): Promise<void> {
  if (!hasBlobToken() || legacyMigrated) return;
  legacyMigrated = true;
  const legacy = await readJsonBlob(LEGACY_BLOB_PATH);
  if (!legacy || typeof legacy !== "object") return;
  const overlay = legacy as LabelOverlay;
  const entries = Object.entries(overlay);
  if (!entries.length) return;
  // Best-effort one-time split of the old monolithic overlay.
  await Promise.all(
    entries.map(async ([id, patch]) => {
      if (!id || !patch) return;
      await put(blobPathFor(id), JSON.stringify(patch), {
        access: "private",
        contentType: "application/json",
        addRandomSuffix: false,
        allowOverwrite: true,
      });
    })
  );
  try {
    await del(LEGACY_BLOB_PATH);
  } catch {
    // keep legacy file if delete fails; per-id files are source of truth now
  }
}

async function readOverlay(): Promise<LabelOverlay> {
  if (hasBlobToken()) {
    await migrateLegacyBlobIfNeeded();
    const overlay: LabelOverlay = {};
    let cursor: string | undefined;
    do {
      const page = await list({
        prefix: BLOB_PREFIX,
        cursor,
        limit: 1000,
      });
      for (const blob of page.blobs) {
        if (!blob.pathname.endsWith(".json")) continue;
        const rawName = blob.pathname.slice(BLOB_PREFIX.length, -".json".length);
        const id = decodeURIComponent(rawName);
        try {
          const res = await fetch(blob.url, {
            headers: {
              Authorization: `Bearer ${process.env.BLOB_READ_WRITE_TOKEN}`,
            },
            cache: "no-store",
          });
          if (!res.ok) {
            // Fall back to authenticated get by pathname for private blobs.
            const data = await readJsonBlob(blob.pathname);
            if (data && typeof data === "object") {
              overlay[id] = data as LabelPatch;
            }
            continue;
          }
          const data = (await res.json()) as LabelPatch;
          overlay[id] = data;
        } catch (err) {
          const data = await readJsonBlob(blob.pathname);
          if (data && typeof data === "object") {
            overlay[id] = data as LabelPatch;
          } else {
            throw err;
          }
        }
      }
      cursor = page.hasMore ? page.cursor : undefined;
    } while (cursor);
    return overlay;
  }

  try {
    const raw = await fs.readFile(LOCAL_LABELS, "utf8");
    try {
      return JSON.parse(raw) as LabelOverlay;
    } catch (err) {
      throw new Error(
        `Corrupt local labels JSON: ${err instanceof Error ? err.message : err}`
      );
    }
  } catch (err) {
    const code = (err as NodeJS.ErrnoException)?.code;
    if (code === "ENOENT") return {};
    throw err;
  }
}

async function writeLocalOverlay(overlay: LabelOverlay): Promise<void> {
  await fs.mkdir(path.dirname(LOCAL_LABELS), { recursive: true });
  const tmp = `${LOCAL_LABELS}.${process.pid}.${Date.now()}.tmp`;
  await fs.writeFile(tmp, JSON.stringify(overlay), "utf8");
  await fs.rename(tmp, LOCAL_LABELS);
}

function mergeRow(seed: RecordRow, overlay: LabelOverlay): RecordRow {
  const patch = overlay[seed.id];
  if (!patch) return { ...seed };
  return {
    ...seed,
    annotator_a: patch.annotator_a ?? seed.annotator_a,
    annotator_b: patch.annotator_b ?? seed.annotator_b,
    adjudicated_label: patch.adjudicated_label ?? seed.adjudicated_label,
  };
}

export async function getMergedRows(): Promise<RecordRow[]> {
  const [seed, overlay] = await Promise.all([loadSeed(), readOverlay()]);
  return seed.map((row) => mergeRow(row, overlay));
}

export async function getRecord(id: string): Promise<RecordRow | null> {
  await loadSeed();
  const seed = seedById!.get(id);
  if (!seed) return null;
  if (hasBlobToken()) {
    await migrateLegacyBlobIfNeeded();
    const data = await readJsonBlob(blobPathFor(id));
    const overlay: LabelOverlay = {};
    if (data && typeof data === "object") overlay[id] = data as LabelPatch;
    return mergeRow(seed, overlay);
  }
  const overlay = await readOverlay();
  return mergeRow(seed, overlay);
}

export function statsFromRows(rows: RecordRow[]) {
  const total = rows.length;
  const aDone = rows.filter((r) => isValidLabel(r.annotator_a)).length;
  const bDone = rows.filter((r) => isValidLabel(r.annotator_b)).length;
  const both = rows.filter(
    (r) => isValidLabel(r.annotator_a) && isValidLabel(r.annotator_b)
  ).length;
  const disagree = rows.filter(
    (r) =>
      isValidLabel(r.annotator_a) &&
      isValidLabel(r.annotator_b) &&
      r.annotator_a !== r.annotator_b
  ).length;
  const adjudicated = rows.filter((r) =>
    isValidLabel(r.adjudicated_label)
  ).length;
  const pendingAdjudication = rows.filter(
    (r) =>
      isValidLabel(r.annotator_a) &&
      isValidLabel(r.annotator_b) &&
      r.annotator_a !== r.annotator_b &&
      !isValidLabel(r.adjudicated_label)
  ).length;
  return {
    total,
    annotator_a_done: aDone,
    annotator_b_done: bDone,
    both_labeled: both,
    disagreements: disagree,
    adjudicated,
    pending_a: total - aDone,
    pending_b: total - bDone,
    pending_adjudication: pendingAdjudication,
    storage: hasBlobToken() ? "vercel-blob" : "local-file",
  };
}

function matchesFilter(
  row: RecordRow,
  role: Role,
  filterName: string
): boolean {
  const field = ROLE_FIELDS[role];
  const a = row.annotator_a;
  const b = row.annotator_b;
  const adj = row.adjudicated_label;

  if (filterName === "all") return true;
  if (filterName === "unlabeled") return !isValidLabel(row[field]);
  if (filterName === "labeled") return isValidLabel(row[field]);
  if (filterName === "disagreements") {
    return (
      isValidLabel(a) &&
      isValidLabel(b) &&
      a !== b &&
      (role !== "adjudicator" || !isValidLabel(adj))
    );
  }
  return true;
}

export async function listIds(role: Role, filterName: string): Promise<string[]> {
  const rows = await getMergedRows();
  return rows
    .filter((r) => r.id && matchesFilter(r, role, filterName))
    .map((r) => r.id);
}

export async function setLabel(
  id: string,
  role: Role,
  label: string | null
): Promise<RecordRow> {
  await loadSeed();
  if (!seedById!.has(id)) throw new KeyError(id);
  if (label && !isValidLabel(label)) throw new Error(`Invalid label: ${label}`);

  const field = ROLE_FIELDS[role];

  if (hasBlobToken()) {
    await migrateLegacyBlobIfNeeded();
    const existing = (await readJsonBlob(blobPathFor(id))) as LabelPatch | null;
    const next: LabelPatch = { ...(existing || {}), [field]: label || "" };
    await put(blobPathFor(id), JSON.stringify(next), {
      access: "private",
      contentType: "application/json",
      addRandomSuffix: false,
      allowOverwrite: true,
    });
    return mergeRow(seedById!.get(id)!, { [id]: next });
  }

  const overlay = await readOverlay();
  const prev = overlay[id] ?? {};
  overlay[id] = { ...prev, [field]: label || "" };
  await writeLocalOverlay(overlay);
  return mergeRow(seedById!.get(id)!, overlay);
}

export function nextId(
  ids: string[],
  currentId: string | null | undefined,
  direction: number
): string | null {
  if (!ids.length) return null;
  if (!currentId || !ids.includes(currentId)) return ids[0];
  const idx = ids.indexOf(currentId);
  const nxt = idx + direction;
  if (nxt < 0 || nxt >= ids.length) return null;
  return ids[nxt];
}

export function queuePosition(ids: string[], recordId: string) {
  if (!ids.includes(recordId)) return { index: 0, total: ids.length };
  return { index: ids.indexOf(recordId) + 1, total: ids.length };
}

export function rowsToCsv(rows: RecordRow[]): string {
  const escape = (v: string) => {
    if (/[",\n\r]/.test(v)) return `"${v.replace(/"/g, '""')}"`;
    return v;
  };
  const lines = [FIELDNAMES.join(",")];
  for (const row of rows) {
    lines.push(FIELDNAMES.map((k) => escape(String(row[k] ?? ""))).join(","));
  }
  return lines.join("\n") + "\n";
}

class KeyError extends Error {
  constructor(id: string) {
    super(`not found: ${id}`);
    this.name = "KeyError";
  }
}

export { KeyError };
