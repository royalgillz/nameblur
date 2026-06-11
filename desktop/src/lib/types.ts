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
}

export interface Transcript {
  language: string;
  segments: TranscriptSegment[];
  words: TranscriptWord[];
}

export interface Peaks {
  duration: number;
  sample_rate: number;
  min: number[];
  max: number[];
}

export interface JobEvent {
  seq?: number;
  type: "progress" | "log" | "result" | "error" | "cancelled" | "status";
  stage?: string;
  fraction?: number | null;
  message?: string;
  status?: string;
  result?: Record<string, unknown> | null;
  error?: string | null;
  [key: string]: unknown;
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
