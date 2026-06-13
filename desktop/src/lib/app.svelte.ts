// Central app state (Svelte 5 runes) + the actions that drive the sidecar.

import * as api from "./api";
import { dirname, joinPath } from "./format";
import type {
  Detection,
  DetectionDocument,
  JobEvent,
  MediaFileEntry,
  MediaInfo,
  NameEntry,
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
  paused: boolean;
}

const MODEL_KEY = "nameblur.model";
const OUTPUT_DIR_KEY = "nameblur.outputDir";
const DIARIZE_KEY = "nameblur.diarize";
const SPEAKER_VIEW_KEY = "nameblur.speakerView";
const OUTPUT_SUBFOLDER = "anonymous_calls";

export const app = $state({
  connected: false,
  folder: null as string | null,
  files: [] as MediaFileEntry[],
  // empty = default: an "anonymous_calls" folder next to the recording
  outputDirOverride: "",
  mediaPath: null as string | null,
  media: null as MediaInfo | null,
  audioSrc: "",
  peaks: null as Peaks | null,
  doc: null as DetectionDocument | null,
  detectionsPath: null as string | null,
  transcript: null as Transcript | null,
  transcriptPath: null as string | null,
  hasHfToken: false,
  diarize: true,
  // how transcript speaker chips read: the real name heard in the audio, or
  // the replacement word the export will say
  speakerView: "original" as "original" | "anonymous",
  dirty: false,
  selectedId: null as number | null,
  pool: [] as string[],
  names: [] as NameEntry[],
  model: "small",
  job: null as JobView | null,
  outputPath: null as string | null,
  error: null as string | null,
  previewBusy: null as number | null,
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
  app.model = localStorage.getItem(MODEL_KEY) ?? app.model;
  app.outputDirOverride = localStorage.getItem(OUTPUT_DIR_KEY) ?? "";
  app.diarize = localStorage.getItem(DIARIZE_KEY) !== "off";
  if (localStorage.getItem(SPEAKER_VIEW_KEY) === "anonymous") app.speakerView = "anonymous";
  try {
    await api.connect();
    app.connected = true;
    app.pool = (await api.replacementPool()).words;
    app.names = (await api.listNames()).names;
    app.hasHfToken = (await api.getSettings()).has_hf_token;
  } catch (e) {
    app.error = String(e);
  }
}

export function setDiarize(on: boolean): void {
  app.diarize = on;
  localStorage.setItem(DIARIZE_KEY, on ? "on" : "off");
}

export async function saveHfToken(token: string | null): Promise<void> {
  try {
    app.hasHfToken = (await api.saveSettings(token)).has_hf_token;
  } catch (e) {
    app.error = `could not save the token: ${e}`;
  }
}

export function setSpeakerView(view: "original" | "anonymous"): void {
  app.speakerView = view;
  localStorage.setItem(SPEAKER_VIEW_KEY, view);
}

/** The stored (real) name for a diarized speaker id ("S1"), if any. */
export function speakerName(id: string): string {
  return app.transcript?.speaker_names?.[id] ?? "";
}

/** Display label for a diarized speaker id, honoring the original/anonymous
 *  view: anonymous shows the replacement word the export will say. */
export function speakerLabel(id: string): string {
  const name = speakerName(id);
  if (!name) return `Speaker ${id.replace(/^S/, "")}`;
  if (app.speakerView === "anonymous" && app.doc) {
    const key = Object.keys(app.doc.replacements).find(
      (k) => k.toLowerCase() === name.toLowerCase(),
    );
    if (key) return app.doc.replacements[key];
  }
  return name;
}

export async function renameSpeaker(id: string, label: string): Promise<void> {
  if (!app.transcript || !app.transcriptPath) return;
  app.transcript.speaker_names = {
    ...(app.transcript.speaker_names ?? {}),
    [id]: label.trim(),
  };
  if (!label.trim()) delete app.transcript.speaker_names[id];
  try {
    await api.saveTranscript(app.transcriptPath, $state.snapshot(app.transcript) as Transcript);
  } catch (e) {
    app.error = `could not save the speaker name: ${e}`;
  }
}

export function setModel(model: string): void {
  app.model = model;
  localStorage.setItem(MODEL_KEY, model);
}

export function setOutputDirOverride(dir: string): void {
  app.outputDirOverride = dir;
  localStorage.setItem(OUTPUT_DIR_KEY, dir);
  if (app.folder) void openFolder(app.folder);
}

/** Where this recording's outputs (anonymized media + JSONs) go. */
export function outputDirFor(mediaPath: string): string {
  return app.outputDirOverride || joinPath(dirname(mediaPath), OUTPUT_SUBFOLDER);
}

export async function openFolder(dir: string): Promise<void> {
  try {
    const res = await api.listMedia(dir, app.outputDirOverride || undefined);
    app.folder = res.dir;
    app.files = res.files;
    if (res.files.length === 0) {
      app.error = "no audio or video files in that folder";
    }
  } catch (e) {
    app.error = String(e);
  }
}

export async function refreshFolder(): Promise<void> {
  if (app.folder) await openFolder(app.folder);
}

export async function openMedia(path: string): Promise<void> {
  app.error = null;
  app.outputPath = null;
  app.doc = null;
  app.transcript = null;
  app.transcriptPath = null;
  app.peaks = null;
  app.selectedId = null;
  app.dirty = false;
  try {
    app.media = await api.probe(path);
    app.mediaPath = path;
    app.audioSrc = api.audioUrl(path);
    // peaks extraction can take a moment on long files; don't block the UI
    api.peaks(path).then(
      (p: Peaks) => (app.peaks = p),
      (e: unknown) => (app.error = `waveform failed: ${e}`),
    );
    // pick up an earlier analysis of the same file if there is one: the
    // output folder is the home location, next-to-the-file the legacy one
    const stem = sansExtension(path).split(/[\\/]/).pop()!;
    const candidates = [
      joinPath(outputDirFor(path), `${stem}.detections.json`),
      `${sansExtension(path)}.detections.json`,
    ];
    app.detectionsPath = candidates[0];
    app.doc = null;
    for (const candidate of candidates) {
      try {
        app.doc = await api.loadDetections(candidate);
        app.detectionsPath = candidate;
        const tPath = candidate.replace(/\.detections\.json$/, ".transcript.json");
        try {
          app.transcript = await api.loadTranscript(tPath);
          app.transcriptPath = tPath;
        } catch {
          app.transcript = null;
        }
        break;
      } catch {
        /* try the next location */
      }
    }
  } catch (e) {
    app.error = String(e);
    app.media = null;
    app.mediaPath = null;
  }
}

function followIntoView(jobId: string, kind: "analyze" | "apply"): Promise<JobEvent> {
  app.job = {
    id: jobId, kind, stage: "starting", fraction: null, logs: [],
    status: "running", paused: false,
  };
  const job = app.job; // the $state proxy, so mutations below stay reactive
  return new Promise((resolve) => {
    api.followJob(jobId, (ev) => {
      if (ev.type === "progress") {
        job.stage = ev.stage ?? job.stage;
        job.fraction = ev.fraction ?? null;
        if (ev.message) job.logs.push(ev.message);
      } else if (ev.type === "log" && ev.message) {
        job.logs.push(ev.message);
      } else if (ev.type === "state") {
        job.paused = ev.paused ?? false;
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
    const { job_id } = await api.startAnalyze({
      path: app.mediaPath,
      model: app.model,
      output_dir: outputDirFor(app.mediaPath),
      diarize: app.diarize && app.hasHfToken,
    });
    const final = await followIntoView(job_id, "analyze");
    if (final.status === "done" && final.result) {
      app.doc = final.result.document as unknown as DetectionDocument;
      app.detectionsPath = final.result.detections_path as string;
      app.dirty = false;
      try {
        app.transcript = await api.loadTranscript(final.result.transcript_path as string);
        app.transcriptPath = final.result.transcript_path as string;
      } catch {
        app.transcript = null;
      }
      void refreshFolder();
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
      void refreshFolder();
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

export async function togglePauseCurrentJob(): Promise<void> {
  if (!app.job || app.job.status !== "running") return;
  if (app.job.paused) await api.resumeJob(app.job.id);
  else await api.pauseJob(app.job.id);
}

export function selectDetection(id: number, seek = true): void {
  app.selectedId = id;
  const det = app.doc?.detections.find((d) => d.id === id);
  if (det && seek) player.seek(Math.max(0, det.start - 0.5));
}

/** Move the selection to the previous/next detection in time order. */
export function selectAdjacentDetection(dir: 1 | -1): void {
  const dets = sortedDetections();
  if (dets.length === 0) return;
  const i = dets.findIndex((d) => d.id === app.selectedId);
  const next = i === -1 ? (dir === 1 ? 0 : dets.length - 1)
    : Math.min(dets.length - 1, Math.max(0, i + dir));
  selectDetection(dets[next].id);
}

const AB_PAD_S = 2.5; // matches the preview window the server builds
const previewCache = new Map<string, string>(); // key -> object URL
let previewAudio: HTMLAudioElement | null = null;

/** A side of the A/B: the untouched audio around a detection. */
export function playOriginal(det: Detection): void {
  previewAudio?.pause();
  player.playRange(Math.max(0, det.start - AB_PAD_S), det.end + AB_PAD_S);
}

/** B side of the A/B: synthesized replacement spliced into the same window. */
export async function playEdited(det: Detection): Promise<void> {
  if (!app.mediaPath || !app.doc) return;
  player.stop();
  previewAudio?.pause();
  const replacement = app.doc.replacements[det.name] ?? "the person";
  const key = `${det.id}|${det.start}|${det.end}|${replacement}`;
  try {
    let url = previewCache.get(key);
    if (!url) {
      app.previewBusy = det.id;
      const { blob } = await api.previewBlob({
        path: app.mediaPath,
        detection: det,
        replacement,
      });
      url = URL.createObjectURL(blob);
      previewCache.set(key, url);
    }
    previewAudio = new Audio(url);
    void previewAudio.play();
  } catch (e) {
    app.error = `preview failed: ${e}`;
  } finally {
    app.previewBusy = null;
  }
}

/** The dictionary entry whose canonical name matches, if any. */
export function dictionaryEntry(name: string): NameEntry | undefined {
  return app.names.find((e) => e.name.toLowerCase() === name.toLowerCase());
}

/** Persist a name (and its replacement) so every future file uses it. */
export async function rememberName(
  name: string,
  replacement?: string | null,
  aliases: string[] = [],
  replaceAliases = false,
): Promise<void> {
  try {
    app.names = (await api.addName(name, aliases, replacement, replaceAliases)).names;
  } catch (e) {
    app.error = `could not save name: ${e}`;
  }
}

export async function forgetName(name: string): Promise<void> {
  try {
    app.names = (await api.removeName(name)).names;
  } catch (e) {
    app.error = `could not remove name: ${e}`;
  }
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
