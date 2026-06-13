<script lang="ts">
  import { onDestroy, onMount } from "svelte";
  import WaveSurfer from "wavesurfer.js";
  import RegionsPlugin, {
    type Region,
  } from "wavesurfer.js/dist/plugins/regions.esm.js";
  import {
    app,
    player,
    selectDetection,
    sortedDetections,
    updateDetectionTimes,
  } from "../app.svelte";
  import { fmtTime } from "../format";

  let container: HTMLDivElement;
  let ws: WaveSurfer | null = null;
  let regions: RegionsPlugin | null = null;
  let audio: HTMLAudioElement | null = null;
  let playing = $state(false);
  let current = $state(0);
  let zoom = $state(0); // 0 = fit to width
  let stopAt: number | null = null;
  let syncingRegions = false;

  const APPLY_COLOR = "rgba(74, 222, 128, 0.25)";
  const SKIP_COLOR = "rgba(148, 163, 184, 0.18)";
  const SELECTED_COLOR = "rgba(74, 222, 128, 0.45)";

  function regionColor(id: number, apply: boolean): string {
    if (id === app.selectedId) return SELECTED_COLOR;
    return apply ? APPLY_COLOR : SKIP_COLOR;
  }

  function rebuildRegions() {
    if (!regions || !app.doc) return;
    syncingRegions = true;
    regions.clearRegions();
    for (const det of app.doc.detections) {
      regions.addRegion({
        id: `det-${det.id}`,
        start: det.start,
        end: det.end,
        color: regionColor(det.id, det.apply),
        drag: true,
        resize: true,
      });
    }
    syncingRegions = false;
  }

  onMount(() => {
    audio = new Audio();
    audio.crossOrigin = "anonymous";
    audio.src = app.audioSrc;
    audio.preload = "auto";

    ws = WaveSurfer.create({
      container,
      media: audio,
      height: 96,
      waveColor: "#3b4a63",
      progressColor: "#7aa2f7",
      cursorColor: "#e0e6f0",
      peaks: app.peaks ? [app.peaks.max] : undefined,
      duration: app.media?.duration,
      minPxPerSec: 0,
      normalize: true,
    });
    regions = ws.registerPlugin(RegionsPlugin.create());
    regions.enableDragSelection({ color: "rgba(122, 162, 247, 0.25)" });

    ws.on("timeupdate", (t: number) => {
      current = t;
      if (stopAt !== null && t >= stopAt) {
        ws?.pause();
        stopAt = null;
      }
    });
    ws.on("play", () => (playing = true));
    ws.on("pause", () => (playing = false));

    regions.on("region-clicked", (region: Region, e: MouseEvent) => {
      e.stopPropagation();
      const id = parseDetId(region.id);
      if (id !== null) selectDetection(id, false);
    });
    regions.on("region-updated", (region: Region) => {
      if (syncingRegions) return;
      const id = parseDetId(region.id);
      if (id !== null) updateDetectionTimes(id, region.start, region.end);
    });
    regions.on("region-created", (region: Region) => {
      if (syncingRegions || parseDetId(region.id) !== null) return;
      // drag-selection by the user: stage a manual detection, drop the
      // temporary region (the real one appears once the dialog confirms)
      const start = region.start;
      const end = region.end;
      region.remove();
      if (app.doc && end - start >= 0.08) {
        app.pendingManual = { start, end, text: "" };
      }
    });

    player.seek = (t: number) => {
      ws?.setTime(t);
    };
    player.playRange = (start: number, end: number) => {
      if (!ws) return;
      stopAt = end;
      ws.setTime(start);
      ws.play();
    };
    player.toggle = () => {
      stopAt = null;
      ws?.playPause();
    };
    player.stop = () => {
      stopAt = null;
      ws?.pause();
    };
  });

  function parseDetId(regionId: string): number | null {
    const m = /^det-(\d+)$/.exec(regionId);
    return m ? parseInt(m[1], 10) : null;
  }

  // re-render the waveform once real peaks arrive
  $effect(() => {
    if (ws && app.peaks) {
      ws.setOptions({ peaks: [app.peaks.max], duration: app.peaks.duration });
    }
  });

  // keep regions in lockstep with the document and selection
  $effect(() => {
    if (!app.doc) {
      regions?.clearRegions();
      return;
    }
    void app.doc.detections.length;
    void app.doc.detections.map((d) => `${d.start}|${d.end}|${d.apply}`).join();
    void app.selectedId;
    rebuildRegions();
  });

  // ws.zoom() insists on browser-decoded audio, which we never have (the
  // waveform renders from server-computed peaks) — set the option directly.
  $effect(() => {
    ws?.setOptions({ minPxPerSec: zoom, autoCenter: true });
  });

  onDestroy(() => {
    ws?.destroy();
    audio?.remove();
  });
</script>

<div class="waveform-block">
  {#if app.doc && app.doc.detections.length > 0}
    {@const dur = app.peaks?.duration ?? app.media?.duration ?? 0}
    <div class="ticks" title="where the names are — click one to jump to it">
      {#each sortedDetections() as det (det.id)}
        {#if dur > 0}
          <button
            class="tick"
            class:off={!det.apply}
            class:sel={det.id === app.selectedId}
            style="left: {(det.start / dur) * 100}%"
            title="{fmtTime(det.start)} {det.name}"
            aria-label="jump to {det.name} at {fmtTime(det.start)}"
            onclick={() => selectDetection(det.id)}
          ></button>
        {/if}
      {/each}
    </div>
  {/if}
  <div class="wave" bind:this={container}></div>
  <div class="controls">
    <button class="icon" onclick={() => player.toggle()} title="play/pause (space)">
      {playing ? "⏸" : "▶"}
    </button>
    <span class="time">{fmtTime(current)} / {fmtTime(app.media?.duration ?? 0)}</span>
    <label class="zoom">
      zoom
      <input type="range" min="0" max="400" step="10" bind:value={zoom} />
    </label>
    <span class="hint">
      drag on the waveform to mark a missed name · space play/pause · ↑↓ detections · a/b compare
    </span>
  </div>
</div>

<style>
  .waveform-block {
    border-bottom: 1px solid var(--border);
    background: var(--panel);
  }
  .wave {
    width: 100%;
  }
  .ticks {
    position: relative;
    height: 0.7rem;
    margin: 0.15rem 0.5rem 0;
  }
  .tick {
    position: absolute;
    top: 0;
    width: 0.5rem;
    height: 0.6rem;
    margin-left: -0.25rem;
    padding: 0;
    border: none;
    border-radius: 2px 2px 0 0;
    background: rgba(74, 222, 128, 0.75); /* same green as the regions */
    cursor: pointer;
  }
  .tick:hover {
    opacity: 1;
    transform: scaleY(1.25);
  }
  .tick.sel {
    background: #4ade80;
    opacity: 1;
    outline: 1px solid #e0e6f0;
  }
  .tick.off {
    background: var(--muted, #6b7280);
    opacity: 0.5;
  }
  .controls {
    display: flex;
    align-items: center;
    gap: 1rem;
    padding: 0.3rem 0.8rem;
    font-size: 0.85rem;
    color: var(--muted);
  }
  .icon {
    background: none;
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--fg);
    width: 2rem;
    height: 1.6rem;
    cursor: pointer;
  }
  .icon:hover {
    border-color: var(--accent);
  }
  .time {
    font-variant-numeric: tabular-nums;
  }
  .zoom {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .hint {
    margin-left: auto;
    font-size: 0.75rem;
    opacity: 0.7;
  }
</style>
