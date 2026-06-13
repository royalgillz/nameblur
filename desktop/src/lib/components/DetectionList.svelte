<script lang="ts">
  import {
    app,
    dictionaryEntry,
    playEdited,
    playOriginal,
    rememberName,
    removeDetection,
    selectDetection,
    setReplacement,
    sortedDetections,
  } from "../app.svelte";
  import { fmtTime } from "../format";
  import type { Detection } from "../types";

  function detections(): Detection[] {
    return sortedDetections();
  }

  function toggleApply(det: Detection) {
    det.apply = !det.apply;
    app.dirty = true;
  }

  function confBadge(det: Detection): string {
    if (det.source !== "ner") return det.source;
    return `${Math.round(det.confidence * 100)}%`;
  }

  /** Already saved with this exact replacement? */
  function remembered(det: Detection): boolean {
    const entry = dictionaryEntry(det.name);
    if (!entry) return false;
    const current = app.doc?.replacements[det.name] ?? null;
    return (entry.replacement ?? null) === current;
  }

  function remember(det: Detection) {
    const replacement = app.doc?.replacements[det.name] ?? null;
    void rememberName(det.name, replacement);
  }

  let rowsEl: HTMLDivElement | undefined = $state();

  // keep the selected row visible when selection comes from elsewhere
  // (waveform click, transcript click, arrow keys)
  $effect(() => {
    if (app.selectedId === null || !rowsEl) return;
    rowsEl
      .querySelector(`[data-row="${app.selectedId}"]`)
      ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });
</script>

<div class="panel">
  <div class="panel-head">
    <h2>Detections</h2>
    {#if app.doc}
      <span class="counts">
        {detections().filter((d) => d.apply).length} of {detections().length} will be replaced
      </span>
      <span class="legend">A = original · B = with replacement</span>
    {/if}
  </div>

  {#if !app.doc}
    <p class="empty">Run an analysis to find spoken names.</p>
  {:else if detections().length === 0}
    <p class="empty">No names detected. Drag on the waveform to mark one manually.</p>
  {:else}
    <div class="rows" bind:this={rowsEl}>
      {#each detections() as det (det.id)}
        <div
          class="row"
          data-row={det.id}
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
            <span
              class="badge"
              class:low={det.source === "ner" && det.confidence < 0.7}
              data-src={det.source}
              title={det.source === "ner" && det.confidence < 0.7
                ? "low confidence — double-check this one"
                : undefined}>{confBadge(det)}</span
            >
            <span class="spacer"></span>
            <button
              class="mini"
              title="play original (a)"
              onclick={(e) => {
                e.stopPropagation();
                playOriginal(det);
              }}>A</button
            >
            <button
              class="mini"
              title="play with replacement (b)"
              disabled={app.previewBusy === det.id}
              onclick={(e) => {
                e.stopPropagation();
                void playEdited(det);
              }}>{app.previewBusy === det.id ? "…" : "B"}</button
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
                title="click to edit the replacement word"
                value={app.doc.replacements[det.name] ?? ""}
                onclick={(e) => e.stopPropagation()}
                onchange={(e) => setReplacement(det.name, e.currentTarget.value)}
              />
              <span class="edit-mark" aria-hidden="true">✎</span>
            </label>
            <button
              class="mini star"
              class:on={remembered(det)}
              title={remembered(det)
                ? "saved: this name always becomes this word, in every file"
                : "remember for every file: always catch this name and use this word"}
              onclick={(e) => {
                e.stopPropagation();
                remember(det);
              }}>{remembered(det) ? "★" : "☆"}</button
            >
            <span class="shared-note">applies to every “{det.name}”</span>
          </div>
        </div>
      {/each}
    </div>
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
  .legend {
    margin-left: auto;
    font-size: 0.72rem;
    color: var(--muted);
    opacity: 0.8;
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
  .badge.low {
    border-color: #e0af68;
    color: #e0af68;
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
  .mini.star.on {
    color: var(--accent);
    border-color: var(--accent);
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
    border-bottom: 1px dashed var(--accent);
    border-radius: 4px;
    color: var(--fg);
    padding: 0.15rem 0.4rem;
    width: 9rem;
  }
  .replacement:hover,
  .replacement:focus {
    border-color: var(--accent);
  }
  .edit-mark {
    color: var(--muted);
    font-size: 0.75rem;
    margin-left: -0.2rem;
    opacity: 0.7;
  }
  .shared-note {
    font-size: 0.72rem;
    opacity: 0.7;
  }
</style>
