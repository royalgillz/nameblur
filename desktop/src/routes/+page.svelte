<script lang="ts">
  import { open as openDialog, save as saveDialog } from "@tauri-apps/plugin-dialog";
  import { revealItemInDir } from "@tauri-apps/plugin-opener";
  import { onMount } from "svelte";
  import {
    addManualDetection,
    analyze,
    app,
    applyExport,
    boot,
    openMedia,
    saveDoc,
  } from "$lib/app.svelte";
  import { basename, fmtTime } from "$lib/format";
  import DetectionList from "$lib/components/DetectionList.svelte";
  import JobPanel from "$lib/components/JobPanel.svelte";
  import Transcript from "$lib/components/Transcript.svelte";
  import Waveform from "$lib/components/Waveform.svelte";

  let manualName = $state("");
  let manualReplacement = $state("");

  const busy = $derived(app.job?.status === "running");

  onMount(() => {
    void boot();
  });

  async function pickFile() {
    const path = await openDialog({
      multiple: false,
      filters: [
        {
          name: "Audio & video",
          extensions: ["mp4", "mov", "mkv", "m4a", "mp3", "wav", "flac", "webm", "ogg"],
        },
      ],
    });
    if (typeof path === "string") await openMedia(path);
  }

  async function exportFile() {
    if (!app.mediaPath) return;
    const dot = app.mediaPath.lastIndexOf(".");
    const suggested = `${basename(app.mediaPath.slice(0, dot))}.anonymized${app.mediaPath.slice(dot)}`;
    const out = await saveDialog({ defaultPath: suggested });
    if (out) await applyExport(out);
  }

  function confirmManual() {
    if (!manualName.trim()) return;
    addManualDetection(manualName.trim(), manualReplacement.trim());
    manualName = "";
    manualReplacement = "";
  }
</script>

<main>
  <header class="toolbar">
    <button class="primary" onclick={() => void pickFile()} disabled={busy}>Open…</button>
    {#if app.media}
      <span class="file" title={app.mediaPath}>
        {basename(app.mediaPath ?? "")}
        <span class="meta">
          {fmtTime(app.media.duration)} · {app.media.has_video ? "video" : "audio"}
        </span>
      </span>
      <label class="model">
        model
        <select bind:value={app.model} disabled={busy}>
          <option value="small">small (fast)</option>
          <option value="medium">medium</option>
          <option value="large-v3-turbo">large-v3-turbo (best)</option>
        </select>
      </label>
      <button onclick={() => void analyze()} disabled={busy}>
        {app.doc ? "Re-analyze" : "Analyze"}
      </button>
    {/if}
    <span class="spacer"></span>
    {#if app.doc}
      <button onclick={() => void saveDoc()} disabled={!app.dirty || busy}>
        {app.dirty ? "Save review" : "Saved"}
      </button>
      <button
        class="primary"
        onclick={() => void exportFile()}
        disabled={busy || !app.doc.detections.some((d) => d.apply)}
      >
        Export…
      </button>
    {/if}
  </header>

  <JobPanel />

  {#if app.error}
    <div class="error">
      {app.error}
      <button class="dismiss" onclick={() => (app.error = null)}>✕</button>
    </div>
  {/if}

  {#if app.outputPath}
    <div class="success">
      Exported to {app.outputPath}
      <button class="link" onclick={() => void revealItemInDir(app.outputPath!)}>
        Show in folder
      </button>
      <button class="dismiss" onclick={() => (app.outputPath = null)}>✕</button>
    </div>
  {/if}

  {#if !app.media}
    <div class="welcome">
      <h1>NameBlur</h1>
      <p>Replace spoken names in a recording with natural-sounding words.</p>
      <p>Everything runs on this computer — nothing is uploaded.</p>
      <button class="primary big" onclick={() => void pickFile()} disabled={!app.connected}>
        {app.connected ? "Open a recording…" : "Starting up…"}
      </button>
    </div>
  {:else}
    {#key app.mediaPath}
      <Waveform />
    {/key}
    <section class="split">
      <DetectionList />
      <Transcript />
    </section>
  {/if}

  {#if app.pendingManual}
    <div class="modal-backdrop">
      <div class="modal">
        <h3>Mark a name</h3>
        <p class="range">
          {fmtTime(app.pendingManual.start)} – {fmtTime(app.pendingManual.end)}
          {#if app.pendingManual.text}· “{app.pendingManual.text}”{/if}
        </p>
        <label>
          Whose name is this?
          <!-- svelte-ignore a11y_autofocus -->
          <input
            autofocus
            bind:value={manualName}
            placeholder="e.g. John Smith"
            onkeydown={(e) => e.key === "Enter" && confirmManual()}
          />
        </label>
        <label>
          Replace with (optional)
          <input
            bind:value={manualReplacement}
            list="replacement-pool"
            placeholder="picked automatically"
            onkeydown={(e) => e.key === "Enter" && confirmManual()}
          />
        </label>
        <div class="modal-actions">
          <button onclick={() => (app.pendingManual = null)}>Cancel</button>
          <button class="primary" onclick={confirmManual} disabled={!manualName.trim()}>
            Add
          </button>
        </div>
      </div>
    </div>
  {/if}
</main>

<style>
  main {
    display: flex;
    flex-direction: column;
    height: 100vh;
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 0.7rem;
    padding: 0.5rem 0.8rem;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
  }
  .file {
    font-weight: 600;
  }
  .meta {
    color: var(--muted);
    font-weight: 400;
    font-size: 0.82rem;
    margin-left: 0.4rem;
  }
  .model {
    color: var(--muted);
    font-size: 0.85rem;
    display: flex;
    align-items: center;
    gap: 0.35rem;
  }
  select,
  input {
    background: var(--bg);
    border: 1px solid var(--border);
    color: var(--fg);
    border-radius: 4px;
    padding: 0.25rem 0.45rem;
    font: inherit;
  }
  .spacer {
    flex: 1;
  }
  button {
    background: none;
    border: 1px solid var(--border);
    color: var(--fg);
    border-radius: 5px;
    padding: 0.3rem 0.85rem;
    cursor: pointer;
    font: inherit;
  }
  button:hover:not(:disabled) {
    border-color: var(--accent);
  }
  button:disabled {
    opacity: 0.45;
    cursor: default;
  }
  button.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #0c1018;
    font-weight: 600;
  }
  button.primary:hover:not(:disabled) {
    filter: brightness(1.1);
  }
  .error,
  .success {
    display: flex;
    align-items: center;
    gap: 0.7rem;
    padding: 0.4rem 0.8rem;
    font-size: 0.85rem;
    border-bottom: 1px solid var(--border);
  }
  .error {
    background: rgba(247, 118, 142, 0.12);
    color: var(--danger);
  }
  .success {
    background: rgba(74, 222, 128, 0.1);
  }
  .dismiss {
    margin-left: auto;
    border: none;
    padding: 0 0.3rem;
  }
  .link {
    background: none;
    border: none;
    color: var(--accent);
    cursor: pointer;
  }
  .welcome {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 0.5rem;
    color: var(--muted);
  }
  .welcome h1 {
    color: var(--fg);
    margin-bottom: 0;
  }
  .welcome p {
    margin: 0.15rem;
  }
  .big {
    margin-top: 1.2rem;
    font-size: 1.05rem;
    padding: 0.55rem 1.4rem;
  }
  .split {
    flex: 1;
    display: grid;
    grid-template-columns: minmax(380px, 5fr) minmax(320px, 6fr);
    min-height: 0;
  }
  .split > :global(*:first-child) {
    border-right: 1px solid var(--border);
  }
  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: rgba(0, 0, 0, 0.55);
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 10;
  }
  .modal {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 1.1rem 1.3rem;
    width: 22rem;
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
  }
  .modal h3 {
    margin: 0;
  }
  .range {
    margin: 0;
    color: var(--muted);
    font-size: 0.85rem;
  }
  .modal label {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    font-size: 0.85rem;
    color: var(--muted);
  }
  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.6rem;
    margin-top: 0.3rem;
  }
</style>
