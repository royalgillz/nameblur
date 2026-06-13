<script lang="ts">
  import { app, cancelCurrentJob, togglePauseCurrentJob } from "../app.svelte";

  let showLog = $state(false);

  const stageLabels: Record<string, string> = {
    starting: "Starting…",
    probe: "Reading file…",
    transcribe: "Transcribing speech…",
    diarize: "Separating speakers…",
    detect: "Finding names…",
    extract: "Extracting audio…",
    splice: "Replacing names…",
    export: "Writing output…",
  };

  const label = $derived(
    app.job ? (stageLabels[app.job.stage] ?? app.job.stage) : "",
  );
  const lastLog = $derived(app.job?.logs.at(-1) ?? "");
</script>

{#if app.job && app.job.status === "running"}
  <div class="jobbar" class:paused={app.job.paused}>
    <span class="stage">
      {app.job.kind === "analyze" ? "Analyzing" : "Exporting"} —
      {app.job.paused ? "Paused (finishing the current step…)" : label}
    </span>
    {#if app.job.fraction !== null}
      <progress value={app.job.fraction} max="1"></progress>
      <span class="pct">{Math.round(app.job.fraction * 100)}%</span>
    {:else if app.job.paused}
      <progress value="0" max="1"></progress>
    {:else}
      <progress></progress>
    {/if}
    <button class="link" onclick={() => (showLog = !showLog)}>
      {showLog ? "hide log" : "show log"}
    </button>
    <button class="pause" onclick={() => void togglePauseCurrentJob()}>
      {app.job.paused ? "Resume" : "Pause"}
    </button>
    <button class="cancel" onclick={() => void cancelCurrentJob()}>Cancel</button>
  </div>
  {#if showLog}
    <div class="log">
      {#each app.job.logs as line}<div>{line}</div>{/each}
    </div>
  {:else if lastLog}
    <div class="lastlog">{lastLog}</div>
  {/if}
{/if}

<style>
  .jobbar {
    display: flex;
    align-items: center;
    gap: 0.7rem;
    padding: 0.45rem 0.8rem;
    background: var(--panel);
    border-bottom: 1px solid var(--border);
    font-size: 0.85rem;
  }
  .stage {
    min-width: 16rem;
  }
  progress {
    flex: 1;
    height: 0.6rem;
    accent-color: var(--accent);
  }
  .pct {
    font-variant-numeric: tabular-nums;
    color: var(--muted);
    min-width: 2.8rem;
    text-align: right;
  }
  .link {
    background: none;
    border: none;
    color: var(--accent);
    cursor: pointer;
    font-size: 0.8rem;
  }
  .pause {
    background: none;
    border: 1px solid var(--border);
    color: var(--fg);
    border-radius: 4px;
    padding: 0.15rem 0.7rem;
    cursor: pointer;
  }
  .pause:hover {
    border-color: var(--accent);
  }
  .jobbar.paused .stage {
    color: var(--muted);
  }
  .cancel {
    background: none;
    border: 1px solid var(--danger);
    color: var(--danger);
    border-radius: 4px;
    padding: 0.15rem 0.7rem;
    cursor: pointer;
  }
  .cancel:hover {
    background: var(--danger);
    color: var(--bg);
  }
  .log {
    max-height: 9rem;
    overflow-y: auto;
    font-family: ui-monospace, monospace;
    font-size: 0.75rem;
    color: var(--muted);
    padding: 0.3rem 0.9rem;
    border-bottom: 1px solid var(--border);
    background: var(--bg);
  }
  .lastlog {
    font-family: ui-monospace, monospace;
    font-size: 0.75rem;
    color: var(--muted);
    padding: 0.15rem 0.9rem 0.35rem;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
