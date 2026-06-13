<script lang="ts">
  import { onMount } from "svelte";
  import * as api from "../api";
  import { app } from "../app.svelte";
  import type { FileRule } from "../types";

  let { onclose }: { onclose: () => void } = $props();

  // editable working copy: replacements as "field = word" lines for easy editing
  interface RuleDraft {
    name: string;
    pattern: string;
    replacementsText: string;
  }

  let drafts = $state<RuleDraft[]>([]);
  let loaded = $state(false);
  let saving = $state(false);
  let testName = $state("");
  let testHints = $state<{ name: string; replacement: string }[] | null>(null);

  onMount(async () => {
    try {
      const { rules } = await api.fileRules();
      drafts = rules.map((r) => ({
        name: r.name,
        pattern: r.pattern,
        replacementsText: Object.entries(r.replacements)
          .map(([k, v]) => `${k} = ${v}`)
          .join("\n"),
      }));
    } catch (e) {
      app.error = `could not load file rules: ${e}`;
    }
    loaded = true;
  });

  function parseReplacements(text: string): Record<string, string> {
    const out: Record<string, string> = {};
    for (const line of text.split(/\n|,(?![^=]*=)/)) {
      const i = line.indexOf("=");
      if (i < 0) continue;
      const key = line.slice(0, i).trim();
      const value = line.slice(i + 1).trim();
      if (key && value) out[key] = value;
    }
    return out;
  }

  function toRules(): FileRule[] {
    return drafts
      .filter((d) => d.pattern.trim())
      .map((d) => ({
        name: d.name.trim(),
        pattern: d.pattern.trim(),
        replacements: parseReplacements(d.replacementsText),
      }));
  }

  async function save() {
    saving = true;
    try {
      await api.saveFileRules(toRules());
      if (testName.trim()) await runTest();
    } catch (e) {
      app.error = `could not save file rules: ${e}`;
    } finally {
      saving = false;
    }
  }

  async function runTest() {
    if (!testName.trim()) {
      testHints = null;
      return;
    }
    try {
      testHints = (await api.testFileRules(testName.trim())).hints;
    } catch {
      testHints = [];
    }
  }

  function addRule() {
    drafts.push({
      name: "",
      pattern: "{date}_{call_type}_{patient_first}_{patient_last_initial}_{cc_first}",
      replacementsText: "patient_first = the patient\ncc_first = CC",
    });
  }
</script>

<svelte:window onkeydown={(e) => e.key === "Escape" && onclose()} />

<!-- svelte-ignore a11y_click_events_have_key_events (Escape on the window closes it) -->
<div class="modal-backdrop" onclick={onclose} role="presentation">
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div class="modal" onclick={(e) => e.stopPropagation()} role="dialog" tabindex="-1">
    <h3>File name rules</h3>
    <p class="help">
      If your file names encode who is on the call, describe the layout once and
      every matching file assigns names automatically. <code>{"{field}"}</code>
      captures one piece between underscores; fields listed under “becomes” are
      treated as names. Example: <code>{"{date}_{call_type}_{patient_first}_{patient_last_initial}_{cc_first}"}</code>
      matches <code>20Apr2026_ccm01_Sehaj_G_Bob.mp3</code>.
    </p>

    {#if !loaded}
      <p class="empty">Loading…</p>
    {:else}
      {#each drafts as draft, i (i)}
        <div class="rule">
          <div class="rule-row">
            <input class="rname" bind:value={draft.name} placeholder="rule name (for you)" />
            <button class="mini danger" title="remove rule" onclick={() => drafts.splice(i, 1)}>✕</button>
          </div>
          <input class="pattern" bind:value={draft.pattern} placeholder={"{date}_{call_type}_{patient_first}…"} spellcheck="false" />
          <textarea
            class="repl"
            bind:value={draft.replacementsText}
            rows="2"
            spellcheck="false"
            placeholder={"patient_first = the patient\ncc_first = CC"}
          ></textarea>
        </div>
      {/each}
      <button class="add" onclick={addRule}>＋ Add a rule</button>

      <div class="test">
        <label>
          Try a file name
          <input
            bind:value={testName}
            placeholder="20Apr2026_ccm01_Sehaj_G_Bob.mp3"
            spellcheck="false"
            onchange={() => void runTest()}
          />
        </label>
        {#if testHints !== null}
          {#if testHints.length === 0}
            <span class="test-result none">no rule matches (save first if you just edited)</span>
          {:else}
            <span class="test-result">
              {testHints.map((h) => `${h.name} → "${h.replacement}"`).join(" · ")}
            </span>
          {/if}
        {/if}
      </div>
    {/if}

    <div class="modal-actions">
      <button onclick={onclose}>Close</button>
      <button class="primary" onclick={() => void save()} disabled={saving || !loaded}>
        {saving ? "Saving…" : "Save rules"}
      </button>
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
    width: 40rem;
    max-width: 90vw;
    max-height: 85vh;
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
    font-size: 0.83rem;
    line-height: 1.5;
  }
  .help code {
    background: var(--bg);
    border-radius: 3px;
    padding: 0 0.25rem;
    font-size: 0.78rem;
  }
  .empty {
    color: var(--muted);
  }
  .rule {
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 0.6rem;
  }
  .rule-row {
    display: flex;
    gap: 0.5rem;
  }
  .rname {
    flex: 1;
  }
  input,
  textarea {
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--fg);
    padding: 0.25rem 0.45rem;
    font: inherit;
    font-size: 0.85rem;
  }
  .pattern,
  .repl {
    font-family: ui-monospace, monospace;
    font-size: 0.8rem;
  }
  .repl {
    resize: vertical;
  }
  .mini {
    width: 1.8rem;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: none;
    color: var(--fg);
    cursor: pointer;
  }
  .mini.danger:hover {
    border-color: var(--danger);
    color: var(--danger);
  }
  .add {
    align-self: flex-start;
    background: none;
    border: 1px dashed var(--border);
    border-radius: 5px;
    color: var(--muted);
    padding: 0.25rem 0.7rem;
    cursor: pointer;
    font: inherit;
    font-size: 0.85rem;
  }
  .add:hover {
    border-color: var(--accent);
    color: var(--accent);
  }
  .test {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    border-top: 1px solid var(--border);
    padding-top: 0.6rem;
  }
  .test label {
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
    font-size: 0.8rem;
    color: var(--muted);
  }
  .test-result {
    font-size: 0.83rem;
    color: #4ade80;
  }
  .test-result.none {
    color: var(--muted);
  }
  .modal-actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.6rem;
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
  button.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #0c1018;
    font-weight: 600;
  }
  button:disabled {
    opacity: 0.45;
    cursor: default;
  }
</style>
