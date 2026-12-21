export type CountImportStatus =
  'queued' | 'reading' | 'needs_mapping' | 'ready' | 'failed' | 'abandoned' | 'confirmed';

export type GuessedMapping = { name?: number; quantity?: number; unit?: number; category?: number };

export type SheetPreview = {
  header_row: number;
  guessed_mapping: GuessedMapping;
  preview: string[][];
};

/** The draft of an Excel/CSV file before its columns are chosen. */
export type MappingDraft = {
  source: 'excel';
  sheets: string[];
  sheet: string;
  header_row: number;
  guessed_mapping: GuessedMapping;
  mapping_confident: boolean;
  preview: string[][];
  sheet_previews: Record<string, SheetPreview>;
};

/** Part 2 (the review) adds the line states; this part only needs how many lines were read. */
export type ReadyDraft = {
  lines: { line_id: string; name_as_written: string }[];
  sheet_date?: string | null;
  /** Pictures read, and the page numbers that could not be read. */
  pages?: { total: number; unreadable: number[] };
  counts?: { duplicates_dropped?: number };
};

export type CountImport = {
  id: number;
  source: 'photo' | 'excel';
  status: CountImportStatus;
  error_code: string;
  error_reason: string;
  created_at: string;
  photo_available: boolean;
  photo_removed: boolean;
  /** How many pictures of the sheet were read (1 for a one-photo sheet). */
  photo_count?: number;
  /** Set once the sheet has been saved as a count. */
  confirmed_count_id?: number | null;
  draft?: MappingDraft | ReadyDraft;
};

export type MappingColumns = { name: number; quantity: number; unit?: number; category?: number };
