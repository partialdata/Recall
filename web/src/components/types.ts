export type Evidence = {
  label?: string | null;
  text?: string | null;
  url?: string | null;
  location?: string | null;
};

export type RecallMatch = {
  recall_id: string;
  source?: string | null;
  title?: string | null;
  recall_date?: string | null;
  brand?: string | null;
  product?: string | null;
  hazard?: string | null;
  reason?: string | null;
  actions?: string | null;
  distribution?: string | null;
  url?: string | null;
  evidence: Evidence[];
  lot_codes: string[];
  best_by_dates: string[];
  match_type: "exact" | "fuzzy";
  score: number;
  matched_fields: string[];
  explanation?: string | null;
};

export type LookupResponse = {
  status: "recalled" | "not_found" | "possible_match";
  matches: RecallMatch[];
  message: string;
};

export type LookupRequest = {
  upc?: string;
  product_hint?: string;
  lot_code?: string;
  best_by_date?: string;
};

export type QAChunk = {
  text: string;
  score: number;
};

export type QAResponse = {
  recall_id: string;
  recall_title?: string | null;
  chunks: QAChunk[];
};

export type QARequest = {
  question: string;
  upc?: string;
  product_hint?: string;
  lot_code?: string;
  best_by_date?: string;
};
