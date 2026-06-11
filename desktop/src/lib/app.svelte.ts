// Central app state (Svelte 5 runes) + the actions that drive the sidecar.

import * as api from "./api";
import type {
  Detection,
  DetectionDocument,
  JobEvent,
  MediaInfo,
  Peaks,
  Transcript,
} from "./types";

export interface JobView {
  id: string;
  kind: "analyze" | "apply";
  stage: string;
  fraction: number | null;
  logs: string[];
  status: "running" | "done" | "error" | "cancelled";
}

export const app = $state({
  connected: false,
  mediaPath: null as string | null,
  media: null as MediaInfo | null,
  audioSrc: "",
  peaks: null as Peaks | null,
  doc: null as DetectionDocument | null,
  detectionsPath: null as string | null,
  transcript: null as Transcript | null,
  dirty: false,
  selectedId: null as number | null,
  pool: [] as string[],
  model: "small",
  job: null as JobView | null,
  outputPath: null as string | null,
  error: null as string | null,
  // set when the user drag-selects a region or double-clicks a word to add
  // a manual detection; a small dialog completes it
  pendingManual: null as { start: number; end: number; text: string } | null,
});

// The waveform component registers the real implementations once mounted.
export const player = {
  seek: (_t: number) => {},
  playRange: (_start: number, _end: number) => {},
  toggle: () => {},
  stop: () => {},
};

function sansExtension(path: string): string {
  return path.replace(/\.[^.\\/]+$/, "");
}

export async function boot(): Promise<void> {
  try {
    await api.connect();
    app.connected = true;
    app.pool = (await api.replacementPool()).words;
  } catch (e) {
    app.error = String(e);
  }
}

export async function openMedia(path: string): Promise<void> {
  app.error = null;
  app.outputPath = null;
  app.doc = null;
  app.transcript = null;
  app.peaks = null;
  app.selectedId = null;
  app.dirty = false;
  try {
    app.media = await api.probe(path);
    app.mediaPath = path;
    app.detectionsPath = `${sansExtension(path)}.detections.json`;
    app.audioSrc = api.audioUrl(path);
    // peaks extraction can take a moment on long files; don't block the UI
    api.peaks(path).then(
      (p: Peaks) => (app.peaks = p),
      (e: unknown) => (app.error = `waveform failed: ${e}`),
    );
    // pick up an earlier analysis of the same file if there is one
    try {
      app.doc = await api.loadDetections(app.detectionsPath);
      try {
        app.transcript = await api.loadTranscript(`${sansExtension(path)}.transcript.json`);
      } catch {
        app.transcript = null;
      }
    } catch {
      app.doc = null;
    }
  } catch (e) {
    app.error = String(e);
    app.media = null;
    app.mediaPath = null;
  }
}

function followIntoView(jobId: string, kind: "analyze" | "apply"): Promise<JobEvent> {
  app.job = { id: jobId, kind, stage: "starting", fraction: null, logs: [], status: "running" };
  const job = app.job; // the $state proxy, so mutations below stay reactive
  return new Promise((resolve) => {
    api.followJob(jobId, (ev) => {
      if (ev.type === "progress") {
        job.stage = ev.stage ?? job.stage;
        job.fraction = ev.fraction ?? null;
        if (ev.message) job.logs.push(ev.message);
      } else if (ev.type === "log" && ev.message) {
        job.logs.push(ev.message);
      } else if (ev.type === "error") {
        job.logs.push(ev.message ?? "failed");
      } else if (ev.type === "status") {
        job.status = (ev.status as JobView["status"]) ?? "done";
        resolve(ev);
      }
    });
  });
}

export async function analyze(): Promise<void> {
  if (!app.mediaPath || app.job?.status === "running") return;
  app.error = null;
  try {
    const { job_id } = await api.startAnalyze({ path: app.mediaPath, model: app.model });
    const final = await followIntoView(job_id, "analyze");
    if (final.status === "done" && final.result) {
      app.doc = final.result.document as unknown as DetectionDocument;
      app.detectionsPath = final.result.detections_path as string;
      app.dirty = false;
      try {
        app.transcript = await api.loadTranscript(final.result.transcript_path as string);
      } catch {
        app.transcript = null;
      }
    } else if (final.status === "error") {
      app.error = (final.error as string) ?? "analysis failed";
    }
  } catch (e) {
    app.error = String(e);
  }
}

export async function saveDoc(): Promise<void> {
  if (!app.doc || !app.detectionsPath) return;
  await api.saveDetections(app.detectionsPath, app.doc);
  app.dirty = false;
}

export async function applyExport(outputPath?: string): Promise<void> {
  if (!app.mediaPath || !app.doc || !app.detectionsPath) return;
  if (app.job?.status === "running") return;
  app.error = null;
  app.outputPath = null;
  try {
    await saveDoc();
    const { job_id } = await api.startApply({
      path: app.mediaPath,
      detections_path: app.detectionsPath,
      output_path: outputPath,
    });
    const final = await followIntoView(job_id, "apply");
    if (final.status === "done" && final.result) {
      app.outputPath = final.result.output_path as string;
    } else if (final.status === "error") {
      app.error = (final.error as string) ?? "export failed";
    }
  } catch (e) {
    app.error = String(e);
  }
}

export async function cancelCurrentJob(): Promise<void> {
  if (app.job && app.job.status === "running") await api.cancelJob(app.job.id);
}

export function selectDetection(id: number, seek = true): void {
  app.selectedId = id;
  const det = app.doc?.detections.find((d) => d.id === id);
  if (det && seek) player.seek(Math.max(0, det.start - 0.5));
}

export function updateDetectionTimes(id: number, start: number, end: number): void {
  const det = app.doc?.detections.find((d) => d.id === id);
  if (!det || end <= start) return;
  det.start = Math.round(start * 1000) / 1000;
  det.end = Math.round(end * 1000) / 1000;
  app.dirty = true;
}

export function setReplacement(name: string, word: string): void {
  if (!app.doc) return;
  app.doc.replacements[name] = word;
  app.dirty = true;
}

export function addManualDetection(name: string, replacement: string): void {
  if (!app.doc || !app.pendingManual) return;
  const { start, end, text } = app.pendingManual;
  const id = Math.max(0, ...app.doc.detections.map((d) => d.id)) + 1;
  const det: Detection = {
    id,
    name,
    matched_text: text || name,
    start: Math.round(start * 1000) / 1000,
    end: Math.round(end * 1000) / 1000,
    confidence: 1.0,
    context: text,
    apply: true,
    source: "manual",
  };
  app.doc.detections.push(det);
  app.doc.detections.sort((a, b) => a.start - b.start);
  if (!(name in app.doc.replacements)) {
    const used = new Set(Object.values(app.doc.replacements));
    app.doc.replacements[name] =
      replacement || app.pool.find((w) => !used.has(w)) || "the person";
  } else if (replacement) {
    app.doc.replacements[name] = replacement;
  }
  app.pendingManual = null;
  app.dirty = true;
  app.selectedId = id;
}

export function removeDetection(id: number): void {
  if (!app.doc) return;
  const i = app.doc.detections.findIndex((d) => d.id === id);
  if (i >= 0) {
    app.doc.detections.splice(i, 1);
    app.dirty = true;
    if (app.selectedId === id) app.selectedId = null;
  }
}

/** Sorted copy used by every view; detections are small, this is cheap. */
export function sortedDetections(): Detection[] {
  return app.doc ? [...app.doc.detections].sort((a, b) => a.start - b.start) : [];
}
