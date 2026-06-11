<script lang="ts">
  import * as api from "../api";
  import {
    app,
    player,
    removeDetection,
    selectDetection,
    setReplacement,
    sortedDetections,
  } from "../app.svelte";
  import { fmtTime } from "../format";
  import type { Detection } from "../types";

  const AB_PAD_S = 2.5; // matches the preview window the server builds

  let previewBusy = $state<number | null>(null);
  let previewAudio: HTMLAudioElement | null = null;
  const previewCache = new Map<string, string>(); // key -> object URL

  function detections(): Detection[] {
    return sortedDetections();
  }

  function toggleApply(det: Detection) {
    det.apply = !det.apply;
    app.dirty = true;
  }

  function playOriginal(det: Detection) {
    previewAudio?.pause();
    player.playRange(Math.max(0, det.start - AB_PAD_S), det.end + AB_PAD_S);
  }

  async function playEdited(det: Detection) {
    if (!app.mediaPath || !app.doc) return;
    player.stop();
    previewAudio?.pause();
    const replacement = app.doc.replacements[det.name] ?? "the person";
    const key = `${det.id}|${det.start}|${det.end}|${replacement}`;
    try {
      let url = previewCache.get(key);
      if (!url) {
        previewBusy = det.id;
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
      previewBusy = null;
    }
  }

  function confBadge(det: Detection): string {
    if (det.source !== "ner") return det.source;
    return `${Math.round(det.confidence * 100)}%`;
  }
</script>

<div class="panel">
  <div class="panel-head">
    <h2>Detections</h2>
    {#if app.doc}
      <span class="counts">
        {detections().filter((d) => d.apply).length} of {detections().length} will be replaced
      </span>
    {/if}
  </div>

  {#if !app.doc}
    <p class="empty">Run an analysis to find spoken names.</p>
  {:else if detections().length === 0}
    <p class="empty">No names detected. Drag on the waveform to mark one manually.</p>
  {:else}
    <div class="rows">
      {#each detections() as det (det.id)}
        <div
          class="row"
          class:selected={det.id === app.selectedId}
          class:skipped={!det.apply}
          onclick={() => selectDetection(det.id)}
          role="row"
          tabindex="0"
          onkeydown={(e) => e.key === "Enter" && selectDetection(det.id)}
        >
          <div class="row-main">
            <input
              type="checkbox"
              checked={det.apply}
              onclick={(e) => {
                e.stopPropagation();
                toggleApply(det);
              }}
              title="replace this one on export"
            />
            <span class="time">{fmtTime(det.start)}</span>
            <span class="name">{det.name}</span>
            {#if det.matched_text !== det.name}
              <span class="heard">“{det.matched_text}”</span>
            {/if}
            <span class="badge" data-src={det.source}>{confBadge(det)}</span>
            <span class="spacer"></span>
            <button
              class="mini"
              title="play original"
              onclick={(e) => {
                e.stopPropagation();
                playOriginal(det);
              }}>A</button
            >
            <button
              class="mini"
              title="play with replacement"
              disabled={previewBusy === det.id}
              onclick={(e) => {
                e.stopPropagation();
                void playEdited(det);
              }}>{previewBusy === det.id ? "…" : "B"}</button
            >
            {#if det.source === "manual"}
              <button
                class="mini danger"
                title="remove manual detection"
                onclick={(e) => {
                  e.stopPropagation();
                  removeDetection(det.id);
                }}>✕</button
              >
            {/if}
          </div>
          {#if det.context}
            <div class="context">…{det.context}…</div>
          {/if}
          <div class="row-replace">
            <label>
              becomes
              <input
                class="replacement"
                list="replacement-pool"
                value={app.doc.replacements[det.name] ?? ""}
                onclick={(e) => e.stopPropagation()}
                onchange={(e) => setReplacement(det.name, e.currentTarget.value)}
              />
            </label>
            <span class="shared-note">applies to every “{det.name}”</span>
          </div>
        </div>
      {/each}
    </div>
    <datalist id="replacement-pool">
      {#each app.pool as word}
        <option value={word}></option>
      {/each}
    </datalist>
  {/if}
</div>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    min-height: 0;
  }
  .panel-head {
    display: flex;
    align-items: baseline;
    gap: 0.8rem;
    padding: 0.5rem 0.8rem;
    border-bottom: 1px solid var(--border);
  }
  h2 {
    font-size: 0.9rem;
    margin: 0;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--muted);
  }
  .counts {
    font-size: 0.8rem;
    color: var(--muted);
  }
  .empty {
    color: var(--muted);
    padding: 1rem;
    font-size: 0.9rem;
  }
  .rows {
    overflow-y: auto;
    min-height: 0;
  }
  .row {
    padding: 0.45rem 0.8rem;
    border-bottom: 1px solid var(--border);
    cursor: pointer;
  }
  .row:hover {
    background: var(--hover);
  }
  .row.selected {
    background: var(--selection);
  }
  .row.skipped {
    opacity: 0.55;
  }
  .row-main {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  .time {
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    font-size: 0.8rem;
    min-width: 4.2rem;
  }
  .name {
    font-weight: 600;
  }
  .heard {
    color: var(--muted);
    font-size: 0.85rem;
  }
  .badge {
    font-size: 0.7rem;
    padding: 0.05rem 0.4rem;
    border-radius: 999px;
    border: 1px solid var(--border);
    color: var(--muted);
  }
  .badge[data-src="dictionary"],
  .badge[data-src="manual"] {
    border-color: var(--accent);
    color: var(--accent);
  }
  .spacer {
    flex: 1;
  }
  .mini {
    width: 1.7rem;
    height: 1.5rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: none;
    color: var(--fg);
    cursor: pointer;
    font-size: 0.75rem;
  }
  .mini:hover:not(:disabled) {
    border-color: var(--accent);
  }
  .mini.danger:hover {
    border-color: var(--danger);
    color: var(--danger);
  }
  .context {
    font-size: 0.8rem;
    color: var(--muted);
    padding: 0.2rem 0 0 2.1rem;
    font-style: italic;
  }
  .row-replace {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding: 0.25rem 0 0 2.1rem;
    font-size: 0.82rem;
    color: var(--muted);
  }
  .replacement {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--fg);
    padding: 0.15rem 0.4rem;
    width: 9rem;
  }
  .shared-note {
    font-size: 0.72rem;
    opacity: 0.7;
  }
</style>
