<script lang="ts">
  import { open as openDialog, save as saveDialog } from "@tauri-apps/plugin-dialog";
  import { revealItemInDir } from "@tauri-apps/plugin-opener";
  import { getCurrentWebview } from "@tauri-apps/api/webview";
  import { onMount } from "svelte";
  import {
    addManualDetection,
    analyze,
    app,
    applyExport,
    boot,
    openFolder,
    openMedia,
    outputDirFor,
    playEdited,
    playOriginal,
    player,
    saveDoc,
    selectAdjacentDetection,
    setModel,
  } from "$lib/app.svelte";
  import { basename, fmtTime, joinPath } from "$lib/format";
  import DetectionList from "$lib/components/DetectionList.svelte";
  import FileList from "$lib/components/FileList.svelte";
  import FileRulesDialog from "$lib/components/FileRulesDialog.svelte";
  import JobPanel from "$lib/components/JobPanel.svelte";
  import NamesDialog from "$lib/components/NamesDialog.svelte";
  import SettingsDialog from "$lib/components/SettingsDialog.svelte";
  import Transcript from "$lib/components/Transcript.svelte";
  import Waveform from "$lib/components/Waveform.svelte";

  let manualName = $state("");
  let manualReplacement = $state("");
  let showNames = $state(false);
  let showRules = $state(false);
  let showSettings = $state(false);
  let dropping = $state(false);

  const busy = $derived(app.job?.status === "running");

  const MEDIA_EXT = /\.(mp4|mov|mkv|m4a|mp3|wav|flac|webm|ogg)$/i;

  onMount(() => {
    void boot();
    const unlisten = getCurrentWebview().onDragDropEvent((event) => {
      if (event.payload.type === "over") {
        dropping = true;
      } else if (event.payload.type === "drop") {
        dropping = false;
        if (busy) return;
        const media = event.payload.paths.find((p) => MEDIA_EXT.test(p));
        if (media) void openMedia(media);
        else if (event.payload.paths[0]) void openFolder(event.payload.paths[0]);
      } else {
        dropping = false;
      }
    });
    return () => void unlisten.then((f) => f());
  });

  function selectedDetection() {
    return app.doc?.detections.find((d) => d.id === app.selectedId);
  }

  function isTyping(e: KeyboardEvent): boolean {
    const t = e.target as HTMLElement;
    return (
      t instanceof HTMLInputElement ||
      t instanceof HTMLTextAreaElement ||
      t instanceof HTMLSelectElement ||
      t.isContentEditable
    );
  }

  function onKeydown(e: KeyboardEvent) {
    if (app.pendingManual || showNames || isTyping(e)) return;
    if (e.key === " ") {
      e.preventDefault();
      player.toggle();
    } else if (e.key === "ArrowDown" || e.key === "ArrowRight") {
      e.preventDefault();
      selectAdjacentDetection(1);
    } else if (e.key === "ArrowUp" || e.key === "ArrowLeft") {
      e.preventDefault();
      selectAdjacentDetection(-1);
    } else if (e.key.toLowerCase() === "a") {
      const det = selectedDetection();
      if (det) playOriginal(det);
    } else if (e.key.toLowerCase() === "b") {
      const det = selectedDetection();
      if (det) void playEdited(det);
    }
  }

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

  async function pickFolder() {
    const dir = await openDialog({ directory: true, title: "Open a folder of recordings" });
    if (typeof dir === "string") await openFolder(dir);
  }

  async function exportFile() {
    if (!app.mediaPath) return;
    const outDir = outputDirFor(app.mediaPath);
    const name = basename(app.mediaPath).replace(/(\.[^.]+)$/, ".anonymized$1");
    const out = await saveDialog({ defaultPath: joinPath(outDir, name) });
    if (out) await applyExport(out);
  }

  function confirmManual() {
    if (!manualName.trim()) return;
    addManualDetection(manualName.trim(), manualReplacement.trim());
    manualName = "";
    manualReplacement = "";
  }
</script>

<svelte:window onkeydown={onKeydown} />

<main>
  <header class="toolbar">
    <button class="primary" onclick={() => void pickFile()} disabled={busy}>Open…</button>
    <button onclick={() => void pickFolder()} disabled={busy}>Open folder…</button>
    {#if app.media}
      <span class="file" title={app.mediaPath}>
        {basename(app.mediaPath ?? "")}
        <span class="meta">
          {fmtTime(app.media.duration)} · {app.media.has_video ? "video" : "audio"}
        </span>
      </span>
      <label class="model">
        model
        <select
          value={app.model}
          onchange={(e) => setModel(e.currentTarget.value)}
          disabled={busy}
        >
          <option value="small">whisper small (fast)</option>
          <option value="medium">whisper medium</option>
          <option value="large-v3-turbo">whisper large-v3-turbo (best)</option>
          <option value="qwen3-asr-0.6b">Qwen3-ASR 0.6B (knows your names)</option>
          <option value="qwen3-asr-1.7b">Qwen3-ASR 1.7B (knows your names, slow)</option>
        </select>
      </label>
      <button class:quiet={app.doc} onclick={() => void analyze()} disabled={busy}>
        {app.doc ? "Re-analyze" : "Analyze"}
      </button>
    {/if}
    <span class="spacer"></span>
    <button onclick={() => (showRules = true)} disabled={!app.connected}>File rules…</button>
    <button onclick={() => (showNames = true)} disabled={!app.connected}>Manage names…</button>
    <button onclick={() => (showSettings = true)} disabled={!app.connected} title="settings">⚙</button>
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

  {#if dropping}
    <div class="drop-hint">Drop the recording to open it</div>
  {/if}

  <div class="body">
    {#if app.folder}
      <FileList />
    {/if}
    <div class="content">
      {#if !app.media}
        <div class="welcome">
          <h1>NameBlur</h1>
          <p>Replace spoken names in a recording with natural-sounding words.</p>
          <p>Everything runs on this computer — nothing is uploaded.</p>
          <button class="primary big" onclick={() => void pickFile()} disabled={!app.connected}>
            {app.connected ? "Open a recording…" : "Starting up…"}
          </button>
          <p class="drophint-text">…or drag a file or folder anywhere into this window</p>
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
    </div>
  </div>

  {#if showNames}
    <NamesDialog onclose={() => (showNames = false)} />
  {/if}

  {#if showRules}
    <FileRulesDialog onclose={() => (showRules = false)} />
  {/if}

  {#if showSettings}
    <SettingsDialog onclose={() => (showSettings = false)} />
  {/if}

  <datalist id="replacement-pool">
    {#each app.pool as word}
      <option value={word}></option>
    {/each}
  </datalist>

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
  button.quiet {
    font-size: 0.82rem;
    padding: 0.25rem 0.6rem;
    color: var(--muted);
  }
  .drop-hint {
    position: fixed;
    inset: 0;
    z-index: 20;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 1.3rem;
    color: var(--fg);
    background: rgba(12, 16, 24, 0.75);
    border: 3px dashed var(--accent);
    pointer-events: none;
  }
  .drophint-text {
    font-size: 0.85rem;
    opacity: 0.7;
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
  .body {
    flex: 1;
    display: flex;
    min-height: 0;
  }
  .content {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-height: 0;
    min-width: 0;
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
