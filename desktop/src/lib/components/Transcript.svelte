<script lang="ts">
  import { app, player, selectDetection, sortedDetections } from "../app.svelte";
  import { fmtTime } from "../format";
  import type { TranscriptWord } from "../types";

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
</script>

<div class="panel">
  <div class="panel-head">
    <h2>Transcript</h2>
    {#if app.transcript}
      <span class="lang">{app.transcript.language}</span>
    {/if}
  </div>
  {#if !app.transcript}
    <p class="empty">The transcript appears here after analysis.</p>
  {:else}
    <div class="segments">
      {#each segments as seg (seg.id)}
        <p class="segment">
          <span class="ts">{fmtTime(seg.start)}</span>
          {#if seg.wordList.length}
            {#each seg.wordList as w, i}{i > 0 ? " " : ""}<button
                class="word"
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
    font-size: 0.8rem;
    color: var(--muted);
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
