// Mirrors of the Python-side JSON contracts (schema.py, server.py).

export interface Detection {
  id: number;
  name: string;
  matched_text: string;
  start: number;
  end: number;
  confidence: number;
  context: string;
  apply: boolean;
  source: string; // ner | dictionary | nickname | fuzzy | manual
}

export interface DetectionDocument {
  source: string;
  audio_index: number;
  sample_rate: number;
  duration: number;
  replacements: Record<string, string>;
  detections: Detection[];
  version: number;
}

export interface AudioStreamInfo {
  index: number;
  audio_index: number;
  codec: string;
  sample_rate: number;
  channels: number;
  bit_rate: number | null;
  duration: number | null;
}

export interface MediaInfo {
  path: string;
  container: string;
  duration: number;
  has_video: boolean;
  audio_streams: AudioStreamInfo[];
}

export interface TranscriptWord {
  text: string;
  start: number;
  end: number;
  score: number;
  segment_id: number;
}

export interface TranscriptSegment {
  id: number;
  text: string;
  start: number;
  end: number;
  speaker?: string | null; // "S1", "S2", ... when diarization ran
}

export interface Transcript {
  language: string;
  segments: TranscriptSegment[];
  words: TranscriptWord[];
  speaker_names?: Record<string, string>; // user renames: S1 -> "Patient"
}

export interface Peaks {
  duration: number;
  sample_rate: number;
  min: number[];
  max: number[];
}

export interface JobEvent {
  seq?: number;
  type: "progress" | "log" | "result" | "error" | "cancelled" | "state" | "status";
  stage?: string;
  fraction?: number | null;
  message?: string;
  paused?: boolean;
  status?: string;
  result?: Record<string, unknown> | null;
  error?: string | null;
  [key: string]: unknown;
}

export interface NameEntry {
  name: string;
  aliases: string[];
  replacement: string | null;
}

export interface MediaFileEntry {
  path: string;
  name: string;
  has_detections: boolean;
  has_output: boolean;
}

export interface FileRule {
  name: string;
  pattern: string;
  replacements: Record<string, string>;
}

export interface SpliceReportDto {
  detection_id: number;
  name: string;
  replacement: string;
  start_s: number;
  end_s: number;
  gain_db: number;
  tts_fit: number;
  squeeze: number;
  truncated: boolean;
}
