<script lang="ts">
  import { app, saveHfToken, setDiarize } from "../app.svelte";

  let { onclose }: { onclose: () => void } = $props();

  let token = $state("");
  let saving = $state(false);

  async function save() {
    if (!token.trim()) return;
    saving = true;
    await saveHfToken(token.trim());
    token = "";
    saving = false;
  }

  async function clear() {
    saving = true;
    await saveHfToken(null);
    saving = false;
  }
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && onclose()} />

<!-- svelte-ignore a11y_click_events_have_key_events (Escape on the window closes it) -->
<div class="modal-backdrop" onclick={onclose} role="presentation">
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="modal" onclick={(e) => e.stopPropagation()} role="dialog" tabindex="-1">
    <h3>Settings</h3>

    <section>
      <h4>Speaker labels (who says what)</h4>
      <p class="help">
        Labels each line of the transcript with the voice that spoke it
        (Speaker 1, Speaker 2 — click a label to rename it to Patient, CC, …).
        Runs fully on this computer, but the speaker model is gated: it needs a
        free Hugging Face account. Create a token at
        <code>huggingface.co/settings/tokens</code> (read access), accept the
        conditions on the
        <code>pyannote/speaker-diarization-community-1</code> model page once,
        then paste the token here. It is stored in the system keychain, never
        in a file.
      </p>
      <div class="row">
        <input
          type="password"
          bind:value={token}
          placeholder={app.hasHfToken ? "token saved — paste to replace" : "hf_…"}
          onkeydown={(e) => e.key === "Enter" && void save()}
        />
        <button onclick={() => void save()} disabled={saving || !token.trim()}>Save</button>
        {#if app.hasHfToken}
          <button class="danger" onclick={() => void clear()} disabled={saving}>Remove</button>
        {/if}
      </div>
      <p class="status">
        {app.hasHfToken ? "✓ token saved" : "no token saved — speaker labels are off"}
      </p>
      <label class="toggle">
        <input
          type="checkbox"
          checked={app.diarize}
          disabled={!app.hasHfToken}
          onchange={(e) => setDiarize(e.currentTarget.checked)}
        />
        label speakers during analysis
      </label>
    </section>

    <div class="modal-actions">
      <button class="primary" onclick={onclose}>Done</button>
    </div>
  </div>
</div>

<style>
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
    width: 30rem;
    max-width: 90vw;
    display: flex;
    flex-direction: column;
    gap: 0.8rem;
  }
  h3,
  h4 {
    margin: 0;
  }
  h4 {
    font-size: 0.9rem;
  }
  section {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
  }
  .help {
    margin: 0;
    color: var(--muted);
    font-size: 0.82rem;
    line-height: 1.5;
  }
  .help code {
    background: var(--bg);
    border-radius: 3px;
    padding: 0 0.25rem;
    font-size: 0.76rem;
  }
  .row {
    display: flex;
    gap: 0.5rem;
  }
  input[type="password"] {
    flex: 1;
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--fg);
    padding: 0.25rem 0.45rem;
    font: inherit;
    font-size: 0.85rem;
  }
  .status {
    margin: 0;
    font-size: 0.78rem;
    color: var(--muted);
  }
  .toggle {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    font-size: 0.85rem;
    color: var(--fg);
  }
  .modal-actions {
    display: flex;
    justify-content: flex-end;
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
  button.danger:hover:not(:disabled) {
    border-color: var(--danger);
    color: var(--danger);
  }
  button.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #0c1018;
    font-weight: 600;
  }
</style>
