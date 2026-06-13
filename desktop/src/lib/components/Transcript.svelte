<script lang="ts">
  import {
    app,
    player,
    renameSpeaker,
    selectDetection,
    setSpeakerView,
    sortedDetections,
    speakerLabel,
    speakerName,
  } from "../app.svelte";
  import { fmtTime } from "../format";
  import type { TranscriptWord } from "../types";

  let editingSpeaker = $state<string | null>(null);
  let editValue = $state("");

  function startRename(id: string) {
    editingSpeaker = id;
    editValue = speakerName(id); // always edit the real name, whatever the view shows
  }

  const hasSpeakers = $derived(app.transcript?.segments.some((s) => s.speaker) ?? false);

  function commitRename() {
    if (editingSpeaker !== null) void renameSpeaker(editingSpeaker, editValue);
    editingSpeaker = null;
  }

  // word -> covering detection id, recomputed when detections move
  const wordHits = $derived.by(() => {
    const hits = new Map<TranscriptWord, number>();
    if (!app.transcript || !app.doc) return hits;
    const dets = sortedDetections();
    for (const w of app.transcript.words) {
      const mid = (w.start + w.end) / 2;
      for (const d of dets) {
        if (mid >= d.start && mid <= d.end) {
          hits.set(w, d.id);
          break;
        }
      }
    }
    return hits;
  });

  const segments = $derived.by(() => {
    if (!app.transcript) return [];
    const bySeg = new Map<number, TranscriptWord[]>();
    for (const w of app.transcript.words) {
      let list = bySeg.get(w.segment_id);
      if (!list) bySeg.set(w.segment_id, (list = []));
      list.push(w);
    }
    return app.transcript.segments.map((s) => ({
      ...s,
      wordList: bySeg.get(s.id) ?? [],
    }));
  });

  function clickWord(w: TranscriptWord) {
    const hit = wordHits.get(w);
    if (hit !== undefined) selectDetection(hit);
    else player.seek(w.start);
  }

  function markWord(w: TranscriptWord) {
    if (!app.doc || wordHits.get(w) !== undefined) return;
    app.pendingManual = { start: w.start, end: w.end, text: w.text };
  }

  let segmentsEl: HTMLDivElement | undefined = $state();

  // scroll the transcript to the selected detection's words
  $effect(() => {
    if (app.selectedId === null || !segmentsEl) return;
    segmentsEl
      .querySelector(`[data-det="${app.selectedId}"]`)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
  });
</script>

<div class="panel">
  <div class="panel-head">
    <h2>Transcript</h2>
    {#if app.transcript}
      <span class="lang">{app.transcript.language}</span>
    {/if}
    {#if hasSpeakers}
      <span class="view-toggle" title="how speaker labels read">
        <button
          class:active={app.speakerView === "original"}
          onclick={() => setSpeakerView("original")}
        >
          Original
        </button>
        <button
          class:active={app.speakerView === "anonymous"}
          onclick={() => setSpeakerView("anonymous")}
        >
          Anonymous
        </button>
      </span>
    {/if}
  </div>
  {#if !app.transcript}
    <p class="empty">The transcript appears here after analysis.</p>
  {:else}
    <div class="segments" bind:this={segmentsEl}>
      {#each segments as seg (seg.id)}
        <p class="segment">
          <button class="ts" title="jump here" onclick={() => player.seek(seg.start)}>
            {fmtTime(seg.start)}
          </button>
          {#if seg.speaker}
            {#if editingSpeaker === seg.speaker}
              <!-- svelte-ignore a11y_autofocus -->
              <input
                class="speaker-edit"
                autofocus
                bind:value={editValue}
                onblur={commitRename}
                onkeydown={(e) => {
                  if (e.key === "Enter") commitRename();
                  if (e.key === "Escape") editingSpeaker = null;
                }}
              />
            {:else}
              <button
                class="speaker"
                data-speaker={seg.speaker}
                title="click to rename this speaker (e.g. Patient, CC)"
                onclick={() => startRename(seg.speaker!)}
              >
                {speakerLabel(seg.speaker)}
              </button>
            {/if}
          {/if}
          {#if seg.wordList.length}
            {#each seg.wordList as w, i}{i > 0 ? " " : ""}<button
                class="word"
                data-det={wordHits.get(w)}
                class:hit={wordHits.get(w) !== undefined}
                class:selected={wordHits.get(w) === app.selectedId}
                onclick={() => clickWord(w)}
                ondblclick={() => markWord(w)}
                title={wordHits.get(w) !== undefined
                  ? "part of a detection"
                  : "click: jump here · double-click: mark as a name"}>{w.text}</button
              >{/each}
          {:else}
            <span class="plain">{seg.text}</span>
          {/if}
        </p>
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
  .lang {
    font-size: 0.7rem;
    color: var(--muted);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 0.05rem 0.45rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
  }
  .view-toggle {
    margin-left: auto;
    display: inline-flex;
    border: 1px solid var(--border);
    border-radius: 999px;
    overflow: hidden;
  }
  .view-toggle button {
    background: none;
    border: none;
    color: var(--muted);
    font: inherit;
    font-size: 0.7rem;
    padding: 0.1rem 0.6rem;
    cursor: pointer;
  }
  .view-toggle button.active {
    background: var(--hover);
    color: var(--accent);
    font-weight: 600;
  }
  .empty {
    color: var(--muted);
    padding: 1rem;
    font-size: 0.9rem;
  }
  .segments {
    overflow-y: auto;
    padding: 0.6rem 0.9rem;
    min-height: 0;
    line-height: 1.85;
  }
  .segment {
    margin: 0 0 0.7rem;
  }
  .ts {
    font-size: 0.72rem;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
    margin-right: 0.5rem;
    user-select: none;
    background: none;
    border: none;
    padding: 0 0.15rem;
    font-family: inherit;
    cursor: pointer;
    border-radius: 3px;
  }
  .ts:hover {
    color: var(--accent);
    background: var(--hover);
    text-decoration: underline;
  }
  .speaker {
    font-size: 0.72rem;
    font-weight: 600;
    color: var(--accent);
    background: none;
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 0.05rem 0.5rem;
    margin-right: 0.45rem;
    cursor: pointer;
    font-family: inherit;
    user-select: none;
  }
  .speaker:hover {
    border-color: var(--accent);
  }
  /* a stable tint per speaker so turns are scannable */
  .speaker[data-speaker="S2"] {
    color: #e0af68;
  }
  .speaker[data-speaker="S3"] {
    color: #4ade80;
  }
  .speaker[data-speaker="S4"] {
    color: #f7768e;
  }
  .speaker-edit {
    font-size: 0.72rem;
    width: 7rem;
    margin-right: 0.45rem;
    background: var(--bg);
    border: 1px solid var(--accent);
    border-radius: 999px;
    color: var(--fg);
    padding: 0.05rem 0.5rem;
    font-family: inherit;
  }
  .word {
    background: none;
    border: none;
    padding: 0 0.05rem;
    margin: 0;
    font: inherit;
    color: var(--fg);
    cursor: pointer;
    border-radius: 3px;
  }
  .word:hover {
    background: var(--hover);
  }
  .word.hit {
    background: rgba(74, 222, 128, 0.18);
    outline: 1px solid rgba(74, 222, 128, 0.4);
  }
  .word.hit.selected {
    background: rgba(74, 222, 128, 0.4);
  }
  .plain {
    color: var(--muted);
  }
</style>
