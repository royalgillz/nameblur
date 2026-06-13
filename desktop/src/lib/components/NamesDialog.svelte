<script lang="ts">
  import { app, forgetName, rememberName } from "../app.svelte";

  let { onclose }: { onclose: () => void } = $props();

  let newName = $state("");
  let newAliases = $state("");
  let newReplacement = $state("");

  function splitAliases(text: string): string[] {
    return text
      .split(",")
      .map((a) => a.trim())
      .filter(Boolean);
  }

  async function add() {
    const name = newName.trim();
    if (!name) return;
    await rememberName(name, newReplacement.trim() || null, splitAliases(newAliases));
    newName = "";
    newAliases = "";
    newReplacement = "";
  }

  // edits replace the alias list outright so deletions stick
  async function saveEntry(name: string, aliases: string, replacement: string) {
    await rememberName(name, replacement.trim() || "", splitAliases(aliases), true);
  }
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && onclose()} />

<!-- svelte-ignore a11y_click_events_have_key_events (Escape on the window closes it) -->
<div class="modal-backdrop" onclick={onclose} role="presentation">
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="modal" onclick={(e) => e.stopPropagation()} role="dialog" tabindex="-1">
    <h3>Name dictionary</h3>
    <p class="help">
      These names are caught in <em>every</em> file you open. A saved replacement
      (e.g. “care coordinator”) is applied automatically.
    </p>

    {#if app.names.length === 0}
      <p class="empty">No saved names yet.</p>
    {:else}
      <div class="entries">
        <div class="entry head">
          <span>Name</span><span>Aliases (comma-separated)</span><span>Becomes</span><span></span>
        </div>
        {#each app.names as entry (entry.name)}
          <div class="entry">
            <span class="ename">{entry.name}</span>
            <input
              value={entry.aliases.join(", ")}
              placeholder="nicknames, spellings…"
              onchange={(e) =>
                void saveEntry(entry.name, e.currentTarget.value, entry.replacement ?? "")}
            />
            <input
              value={entry.replacement ?? ""}
              list="replacement-pool"
              placeholder="from the pool"
              onchange={(e) =>
                void saveEntry(entry.name, entry.aliases.join(", "), e.currentTarget.value)}
            />
            <button class="mini danger" title="remove" onclick={() => void forgetName(entry.name)}>
              ✕
            </button>
          </div>
        {/each}
      </div>
    {/if}

    <div class="entry add">
      <input bind:value={newName} placeholder="e.g. John Smith" onkeydown={(e) => e.key === "Enter" && void add()} />
      <input bind:value={newAliases} placeholder="Johnny, Jon…" onkeydown={(e) => e.key === "Enter" && void add()} />
      <input bind:value={newReplacement} list="replacement-pool" placeholder="e.g. care coordinator" onkeydown={(e) => e.key === "Enter" && void add()} />
      <button class="mini" title="add" onclick={() => void add()} disabled={!newName.trim()}>＋</button>
    </div>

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
    width: 42rem;
    max-width: 90vw;
    max-height: 80vh;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 0.7rem;
  }
  h3 {
    margin: 0;
  }
  .help {
    margin: 0;
    color: var(--muted);
    font-size: 0.85rem;
  }
  .empty {
    color: var(--muted);
    font-size: 0.9rem;
    margin: 0.4rem 0;
  }
  .entries {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
  }
  .entry {
    display: grid;
    grid-template-columns: 10rem 1fr 11rem 2rem;
    gap: 0.5rem;
    align-items: center;
  }
  .entry.head {
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
  }
  .ename {
    font-weight: 600;
    font-size: 0.9rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  input {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--fg);
    padding: 0.25rem 0.45rem;
    font: inherit;
    font-size: 0.85rem;
    min-width: 0;
  }
  .entry.add {
    margin-top: 0.3rem;
    padding-top: 0.6rem;
    border-top: 1px solid var(--border);
  }
  .mini {
    width: 1.8rem;
    height: 1.6rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: none;
    color: var(--fg);
    cursor: pointer;
  }
  .mini:hover:not(:disabled) {
    border-color: var(--accent);
  }
  .mini:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .mini.danger:hover {
    border-color: var(--danger);
    color: var(--danger);
  }
  .modal-actions {
    display: flex;
    justify-content: flex-end;
  }
  button.primary {
    background: var(--accent);
    border: 1px solid var(--accent);
    color: #0c1018;
    font-weight: 600;
    border-radius: 5px;
    padding: 0.3rem 0.85rem;
    cursor: pointer;
    font: inherit;
  }
</style>
