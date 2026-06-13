<script lang="ts">
  import { open as openDialog } from "@tauri-apps/plugin-dialog";
  import { app, openMedia, setOutputDirOverride } from "../app.svelte";
  import { basename, joinPath } from "../format";

  const busy = $derived(app.job?.status === "running");

  async function changeOutputDir() {
    const dir = await openDialog({ directory: true, title: "Choose the output folder" });
    if (typeof dir === "string") setOutputDirOverride(dir);
  }

  function outputLabel(): string {
    if (app.outputDirOverride) return app.outputDirOverride;
    return app.folder ? joinPath(app.folder, "anonymous_calls") : "anonymous_calls (next to each file)";
  }
</script>

<aside class="filelist">
  <div class="head">
    <span class="title" title={app.folder}>{basename(app.folder ?? "")}</span>
    <span class="count">{app.files.length}</span>
  </div>
  <div class="rows">
    {#each app.files as f (f.path)}
      <button
        class="file"
        class:active={f.path === app.mediaPath}
        disabled={busy}
        title={f.path}
        onclick={() => void openMedia(f.path)}
      >
        <span class="fname">{f.name}</span>
        <span class="badges">
          {#if f.has_output}
            <span class="badge done" title="anonymized file exists in the output folder">done</span>
          {:else if f.has_detections}
            <span class="badge reviewed" title="analyzed — review and export pending">analyzed</span>
          {/if}
        </span>
      </button>
    {/each}
  </div>
  <div class="foot">
    <span class="out-label">output</span>
    <button class="out" title="anonymized files and review JSONs go here — click to change" onclick={() => void changeOutputDir()}>
      {basename(outputLabel())}
    </button>
    {#if app.outputDirOverride}
      <button class="reset" title="back to the default (anonymous_calls next to each file)" onclick={() => setOutputDirOverride("")}>↺</button>
    {/if}
  </div>
</aside>

<style>
  .filelist {
    display: flex;
    flex-direction: column;
    min-height: 0;
    width: 15rem;
    border-right: 1px solid var(--border);
    background: var(--panel);
  }
  .head {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    padding: 0.5rem 0.8rem;
    border-bottom: 1px solid var(--border);
  }
  .title {
    font-size: 0.85rem;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .count {
    font-size: 0.75rem;
    color: var(--muted);
  }
  .rows {
    flex: 1;
    overflow-y: auto;
    min-height: 0;
  }
  .file {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    width: 100%;
    padding: 0.4rem 0.8rem;
    background: none;
    border: none;
    border-bottom: 1px solid var(--border);
    color: var(--fg);
    cursor: pointer;
    text-align: left;
    font: inherit;
    font-size: 0.82rem;
  }
  .file:hover:not(:disabled) {
    background: var(--hover);
  }
  .file.active {
    background: var(--selection);
  }
  .file:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .fname {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .badge {
    font-size: 0.65rem;
    padding: 0.05rem 0.35rem;
    border-radius: 999px;
    border: 1px solid var(--border);
    color: var(--muted);
  }
  .badge.done {
    border-color: #4ade80;
    color: #4ade80;
  }
  .badge.reviewed {
    border-color: var(--accent);
    color: var(--accent);
  }
  .foot {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    padding: 0.4rem 0.8rem;
    border-top: 1px solid var(--border);
    font-size: 0.75rem;
    color: var(--muted);
  }
  .out {
    flex: 1;
    background: none;
    border: 1px dashed var(--border);
    border-radius: 4px;
    color: var(--fg);
    padding: 0.15rem 0.4rem;
    cursor: pointer;
    font: inherit;
    font-size: 0.75rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .out:hover {
    border-color: var(--accent);
  }
  .reset {
    background: none;
    border: none;
    color: var(--muted);
    cursor: pointer;
    font-size: 0.85rem;
  }
  .reset:hover {
    color: var(--accent);
  }
</style>
