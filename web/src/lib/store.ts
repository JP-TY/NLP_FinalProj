import { promises as fs } from "fs";
import path from "path";
import { get, put } from "@vercel/blob";
import {
  FIELDNAMES,
  ROLE_FIELDS,
  type LabelOverlay,
  type RecordRow,
  type Role,
  isValidLabel,
} from "./schema";

const BLOB_PATHNAME = "annotation/labels.json";
const LOCAL_LABELS = path.join(process.cwd(), "data", "labels.json");
const SEED_PATH = path.join(process.cwd(), "data", "seed.json");

let seedCache: RecordRow[] | null = null;
let seedById: Map<string, RecordRow> | null = null;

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

async function readOverlay(): Promise<LabelOverlay> {
  if (hasBlobToken()) {
    try {
      const result = await get(BLOB_PATHNAME, {
        access: "private",
        useCache: false,
      });
      if (!result || result.statusCode !== 200 || !result.stream) return {};
      const text = await new Response(result.stream).text();
      if (!text) return {};
      return JSON.parse(text) as LabelOverlay;
    } catch {
      return {};
    }
  }

  try {
    const raw = await fs.readFile(LOCAL_LABELS, "utf8");
    return JSON.parse(raw) as LabelOverlay;
  } catch {
    return {};
  }
}

async function writeOverlay(overlay: LabelOverlay): Promise<void> {
  const body = JSON.stringify(overlay);
  if (hasBlobToken()) {
    await put(BLOB_PATHNAME, body, {
      access: "private",
      contentType: "application/json",
      addRandomSuffix: false,
      allowOverwrite: true,
    });
    return;
  }
  await fs.mkdir(path.dirname(LOCAL_LABELS), { recursive: true });
  await fs.writeFile(LOCAL_LABELS, body, "utf8");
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
  return {
    total,
    annotator_a_done: aDone,
    annotator_b_done: bDone,
    both_labeled: both,
    disagreements: disagree,
    adjudicated,
    pending_a: total - aDone,
    pending_b: total - bDone,
    pending_adjudication: Math.max(0, disagree - adjudicated),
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

  const overlay = await readOverlay();
  const prev = overlay[id] ?? {};
  const field = ROLE_FIELDS[role];
  overlay[id] = { ...prev, [field]: label || "" };
  await writeOverlay(overlay);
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
