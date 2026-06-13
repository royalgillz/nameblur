// Client for the local Python sidecar. The Rust shell hands us host/port and
// the per-session token after it spawns the process.

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import type {
  Detection,
  DetectionDocument,
  FileRule,
  JobEvent,
  MediaFileEntry,
  MediaInfo,
  NameEntry,
  Peaks,
  Transcript,
} from "./types";

interface SidecarInfo {
  port: number;
  token: string;
}

let sidecar: SidecarInfo | null = null;

/** Resolve once the sidecar handshake has happened (event or poll). */
export async function connect(timeoutMs = 60000): Promise<void> {
  if (sidecar) return;
  const fromEvent = new Promise<SidecarInfo>((resolve) => {
    listen<SidecarInfo>("sidecar-ready", (e) => resolve(e.payload));
  });
  const poll = (async () => {
    for (;;) {
      const info = await invoke<SidecarInfo | null>("sidecar_info");
      if (info) return info;
      await new Promise((r) => setTimeout(r, 300));
    }
  })();
  const timeout = new Promise<never>((_, reject) =>
    setTimeout(() => reject(new Error("the processing engine did not start")), timeoutMs),
  );
  sidecar = await Promise.race([fromEvent, poll, timeout]);
}

function base(): string {
  if (!sidecar) throw new Error("sidecar not connected yet");
  return `http://127.0.0.1:${sidecar.port}`;
}

function headers(): Record<string, string> {
  return { "X-NameBlur-Token": sidecar!.token, "Content-Type": "application/json" };
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${base()}${path}`, {
    method,
    headers: headers(),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* keep status code */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

/** URL with the token in the query string, for <audio> and EventSource. */
export function tokenUrl(path: string, params: Record<string, string> = {}): string {
  const url = new URL(`${base()}${path}`);
  for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
  url.searchParams.set("token", sidecar!.token);
  return url.toString();
}

export const probe = (path: string) => request<MediaInfo>("POST", "/media/probe", { path });

export const peaks = (path: string, buckets = 4000) =>
  request<Peaks>(
    "GET",
    `/media/peaks?path=${encodeURIComponent(path)}&buckets=${buckets}`,
  );

export const audioUrl = (path: string) => tokenUrl("/media/audio", { path });

export const loadDetections = (path: string) =>
  request<DetectionDocument>("GET", `/detections?path=${encodeURIComponent(path)}`);

export const saveDetections = (path: string, document: DetectionDocument) =>
  request<{ saved: string }>("PUT", "/detections", { path, document });

export const loadTranscript = (path: string) =>
  request<Transcript>("GET", `/transcript?path=${encodeURIComponent(path)}`);

export const saveTranscript = (path: string, document: Transcript) =>
  request<{ saved: string }>("PUT", "/transcript", { path, document });

export const getSettings = () => request<{ has_hf_token: boolean }>("GET", "/settings");

export const saveSettings = (hfToken: string | null) =>
  request<{ has_hf_token: boolean }>("PUT", "/settings", { hf_token: hfToken });

export const replacementPool = () =>
  request<{ words: string[] }>("GET", "/replacement-pool");

export const startAnalyze = (opts: {
  path: string;
  model?: string;
  threshold?: number;
  chunk_minutes?: number;
  output_dir?: string;
  diarize?: boolean;
}) => request<{ job_id: string }>("POST", "/jobs/analyze", opts);

export const listMedia = (dir: string, outputDir?: string) =>
  request<{ dir: string; output_dir: string; files: MediaFileEntry[] }>(
    "GET",
    `/media/list?dir=${encodeURIComponent(dir)}` +
      (outputDir ? `&output_dir=${encodeURIComponent(outputDir)}` : ""),
  );

export const fileRules = () => request<{ rules: FileRule[] }>("GET", "/filerules");

export const saveFileRules = (rules: FileRule[]) =>
  request<{ rules: FileRule[] }>("PUT", "/filerules", { rules });

export const testFileRules = (filename: string) =>
  request<{ hints: { name: string; replacement: string }[] }>(
    "GET",
    `/filerules/test?filename=${encodeURIComponent(filename)}`,
  );

export const startApply = (opts: {
  path: string;
  detections_path: string;
  output_path?: string;
  voice?: string;
}) => request<{ job_id: string }>("POST", "/jobs/apply", opts);

export const cancelJob = (jobId: string) =>
  request<{ cancelled: boolean }>("POST", `/jobs/${jobId}/cancel`);

export const pauseJob = (jobId: string) =>
  request<{ paused: boolean }>("POST", `/jobs/${jobId}/pause`);

export const resumeJob = (jobId: string) =>
  request<{ resumed: boolean }>("POST", `/jobs/${jobId}/resume`);

export const listNames = () => request<{ names: NameEntry[] }>("GET", "/names");

export const addName = (
  name: string,
  aliases: string[] = [],
  replacement?: string | null,
  replace = false,
) => request<{ names: NameEntry[] }>("POST", "/names", { name, aliases, replacement, replace });

export const removeName = (name: string) =>
  request<{ names: NameEntry[] }>("DELETE", `/names/${encodeURIComponent(name)}`);

/** Follow a job's SSE stream. Returns an unsubscribe function. */
export function followJob(
  jobId: string,
  onEvent: (ev: JobEvent) => void,
): () => void {
  const es = new EventSource(tokenUrl(`/jobs/${jobId}/events`));
  let lastSeq = -1;
  es.onmessage = (msg) => {
    const ev = JSON.parse(msg.data) as JobEvent;
    // The stream replays from the start on auto-reconnect; drop what we saw.
    if (typeof ev.seq === "number") {
      if (ev.seq <= lastSeq) return;
      lastSeq = ev.seq;
    }
    onEvent(ev);
    if (ev.type === "status") es.close();
  };
  return () => es.close();
}

/** Synthesized-and-spliced preview snippet for one detection. */
export async function previewBlob(opts: {
  path: string;
  detection: Detection;
  replacement: string;
  voice?: string;
}): Promise<{ blob: Blob; windowStart: number; windowEnd: number }> {
  const res = await fetch(`${base()}/preview`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({
      path: opts.path,
      name: opts.detection.name,
      replacement: opts.replacement,
      start: opts.detection.start,
      end: opts.detection.end,
      voice: opts.voice,
    }),
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* keep status code */
    }
    throw new Error(detail);
  }
  return {
    blob: await res.blob(),
    windowStart: parseFloat(res.headers.get("X-Window-Start") ?? "0"),
    windowEnd: parseFloat(res.headers.get("X-Window-End") ?? "0"),
  };
}
