export const VALID_LABELS = ["positive", "neutral", "negative"] as const;
export type Label = (typeof VALID_LABELS)[number];

export const ROLE_FIELDS = {
  a: "annotator_a",
  b: "annotator_b",
  adjudicator: "adjudicated_label",
} as const;

export type Role = keyof typeof ROLE_FIELDS;

export const FIELDNAMES = [
  "id",
  "thread_id",
  "record_type",
  "subreddit",
  "score",
  "text_clean",
  "label_suggestion",
  "suggestion_confidence",
  "suggestion_model",
  "annotator_a",
  "annotator_b",
  "adjudicated_label",
] as const;

export type RecordRow = {
  id: string;
  thread_id: string;
  record_type: string;
  subreddit: string;
  score: string;
  text_clean: string;
  label_suggestion: string;
  suggestion_confidence: string;
  suggestion_model: string;
  annotator_a: string;
  annotator_b: string;
  adjudicated_label: string;
};

export type LabelOverlay = Record<
  string,
  Partial<Pick<RecordRow, "annotator_a" | "annotator_b" | "adjudicated_label">>
>;

export function isValidLabel(value: string | null | undefined): value is Label {
  return !!value && (VALID_LABELS as readonly string[]).includes(value);
}

export function isRole(value: string): value is Role {
  return value in ROLE_FIELDS;
}
