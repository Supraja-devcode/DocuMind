/* DocuMind frontend — plain fetch calls, no framework, no fake data.
   Every number on screen comes from /api/*. */
"use strict";
const $ = (id) => document.getElementById(id);
let docs = [];
let selectedId = null;

function notice(msg, kind = "") {
  const el = $("notice");
  el.innerHTML = msg ? `<div class="notice ${kind}" role="status">${msg}</div>` : "";
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status}).`);
  return data;
}

document.querySelectorAll("nav.tabs button").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("nav.tabs button").forEach((b) => b.setAttribute("aria-selected", "false"));
    btn.setAttribute("aria-selected", "true");
    document.querySelectorAll("main > section").forEach((s) => { s.hidden = true; });
    $("tab-" + btn.dataset.tab).hidden = false;
    if (btn.dataset.tab === "reports") renderQualitySummary();
    notice("");
  });
});

async function refresh() {
  try {
    const stats = await api("/api/stats");
    $("stats").textContent = stats.documents === 0
      ? "No documents yet."
      : `${stats.documents} document(s) · ${Number(stats.words).toLocaleString()} words in total · ${(stats.bytes / 1024).toFixed(1)} KB uploaded. These are real counts from your local database.`;
  } catch (e) { $("stats").textContent = "Could not load document counts: " + e.message; }
  try {
    docs = await api("/api/documents");
  } catch (e) { notice("Could not load documents: " + esc(e.message), "error"); return; }
  const tbody = document.querySelector("#docTable tbody");
  tbody.innerHTML = "";
  $("emptyDocs").hidden = docs.length > 0;
  for (const d of docs) {
    const tr = document.createElement("tr");
    tr.tabIndex = 0;
    tr.innerHTML = `<td>${esc(d.filename)}</td><td>${d.words}</td>` +
      `<td><span class="badge ${d.quality_score >= 80 ? "pass" : d.quality_score >= 50 ? "warn" : "fail"}">${d.quality_score}/100</span></td>` +
      `<td class="small muted">${esc(d.created_at)}</td><td></td>`;
    const del = document.createElement("button");
    del.className = "secondary small"; del.textContent = "Delete";
    del.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      if (!confirm(`Delete ${d.filename}?`)) return;
      try { await api(`/api/documents/${d.id}`, { method: "DELETE" }); notice(`${esc(d.filename)} deleted.`); if (selectedId === d.id) { $("docDetail").hidden = true; selectedId = null; } await refresh(); }
      catch (e) { notice(esc(e.message), "error"); }
    });
    tr.lastChild.appendChild(del);
    tr.addEventListener("click", () => showDoc(d.id));
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter") showDoc(d.id); });
    tbody.appendChild(tr);
  }
  for (const sel of [$("compareA"), $("compareB")]) {
    sel.innerHTML = docs.map((d) => `<option value="${d.id}">${esc(d.filename)}</option>`).join("") || "<option value=''>No documents yet</option>";
  }
  if (docs.length >= 2) { $("compareB").value = docs[1].id; }
}

async function showDoc(id) {
  selectedId = id;
  try {
    const d = await api(`/api/documents/${id}`);
    $("docDetail").hidden = false;
    $("detailTitle").textContent = d.filename;
    $("detailMeta").textContent = `${d.words} words · ${d.size_bytes} bytes · ${d.file_type} · added ${d.created_at}`;
    $("detailWarnings").innerHTML = d.warnings.map((w) => `<div class="notice warn">${esc(w)}</div>`).join("");
    $("scoreNote").textContent = `This document scored ${d.quality_score}/100.`;
    const f = d.fields;
    const list = (label, items) => items.length ? `<p><strong>${label}:</strong> ${items.map(esc).join(", ")}</p>` : `<p><strong>${label}:</strong> <span class="muted">none found</span></p>`;
    $("fields").innerHTML = list("Dates", f.dates) + list("Amounts", f.amounts) + list("Emails", f.emails)
      + list("Phones", f.phones) + list("Percentages", f.percentages) + list("References", f.references)
      + (f.key_values.length ? `<table><thead><tr><th>Label</th><th>Value</th></tr></thead><tbody>${f.key_values.map((kv) => `<tr><td>${esc(kv.label)}</td><td>${esc(kv.value)}</td></tr>`).join("")}</tbody></table>` : "<p class='muted'>No labelled fields like “Total: …” were found.</p>")
      + (d.top_terms.length ? `<p class="small muted">Most frequent words: ${d.top_terms.map((t) => `${esc(t.term)} (${t.count})`).join(", ")}.</p>` : "");
    $("quality").innerHTML = `<table><thead><tr><th>Check</th><th>Result</th><th>What it means</th></tr></thead><tbody>${
      d.quality.map((c) => `<tr><td>${esc(c.name)}</td><td><span class="badge ${c.status}">${c.status}</span></td><td>${esc(c.detail)}</td></tr>`).join("")}</tbody></table>`;
    $("rawText").textContent = d.raw_text || "(no text)";
    $("cleanText").textContent = d.clean_text || "(no text)";
    $("dupResults").innerHTML = "";
    $("docDetail").scrollIntoView({ behavior: "auto", block: "start" });
  } catch (e) { notice(esc(e.message), "error"); }
}

$("uploadBtn").addEventListener("click", async () => {
  const files = $("fileInput").files;
  if (!files.length) { notice("Choose a file first.", "warn"); return; }
  for (const file of files) {
    const form = new FormData(); form.append("file", file);
    try {
      const res = await fetch("/api/upload", { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `Upload failed (${res.status}).`);
      notice(`Uploaded ${esc(file.name)} — quality ${data.quality_score}/100, ${data.words} words.`);
    } catch (e) {
      notice(`Could not upload ${esc(file.name)}: ${esc(e.message)}`, "error");
    }
  }
  $("fileInput").value = "";
  await refresh();
});

$("sampleBtn").addEventListener("click", async () => {
  try {
    const data = await api("/api/load-samples", { method: "POST" });
    notice(data.message || `Loaded ${data.loaded} sample document(s).`);
    await refresh();
  } catch (e) { notice(esc(e.message), "error"); }
});

$("dupBtn").addEventListener("click", async () => {
  if (!selectedId) return;
  try {
    const data = await api(`/api/documents/${selectedId}/duplicates`);
    $("dupResults").innerHTML = data.duplicates.length
      ? `<h3>Possible duplicates</h3><ul class="clean">${data.duplicates.map((d) => `<li>${esc(d.filename)} — ${d.similarity_pct}% similar</li>`).join("")}</ul><p class="small muted">${esc(data.note)}</p>`
      : `<p class="muted" style="margin-top:16px">No other document shares 30% or more of its 5-word phrases with this one.</p>`;
  } catch (e) { notice(esc(e.message), "error"); }
});

$("deleteDocBtn").addEventListener("click", async () => {
  if (!selectedId) return;
  const d = docs.find((x) => x.id === selectedId);
  if (!confirm(`Delete ${d ? d.filename : "this document"}?`)) return;
  try { await api(`/api/documents/${selectedId}`, { method: "DELETE" }); notice("Document deleted."); $("docDetail").hidden = true; selectedId = null; await refresh(); }
  catch (e) { notice(esc(e.message), "error"); }
});

$("searchBtn").addEventListener("click", async () => {
  const q = $("searchInput").value.trim();
  try {
    const data = await api(`/api/search?q=${encodeURIComponent(q)}`);
    $("searchResults").innerHTML = `<p class="muted">${esc(data.message)}</p>` +
      data.results.map((r) => `<div class="notice"><strong>${esc(r.filename)}</strong><br><span class="small">${r.snippet}</span><br><button class="secondary small" data-doc="${r.id}">Open document</button></div>`).join("");
    document.querySelectorAll("#searchResults [data-doc]").forEach((b) => b.addEventListener("click", async () => {
      document.querySelector('[data-tab="documents"]').click();
      await showDoc(Number(b.dataset.doc));
    }));
  } catch (e) { notice(esc(e.message), "error"); }
});
$("searchInput").addEventListener("keydown", (ev) => { if (ev.key === "Enter") $("searchBtn").click(); });

$("askBtn").addEventListener("click", async () => {
  const q = $("askInput").value.trim();
  try {
    const data = await api("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question: q }) });
    $("askResults").innerHTML = `<div class="notice ${data.answer ? "" : "warn"}"><p>${esc(data.message)}</p>` +
      (data.answer ? `<p><strong>Answer:</strong> ${esc(data.answer)}</p>` : "") +
      data.evidence.map((e) => `<p class="small">From <strong>${esc(e.filename)}</strong>, sentence ${e.sentence_no}: “${esc(e.sentence)}”</p>`).join("") + `</div>`;
  } catch (e) { notice(esc(e.message), "error"); }
});

$("compareBtn").addEventListener("click", async () => {
  const a = Number($("compareA").value), b = Number($("compareB").value);
  if (!a || !b) { notice("Upload at least two documents first.", "warn"); return; }
  try {
    const data = await api("/api/compare", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ a, b }) });
    const li = (items) => items.length ? `<ul class="clean">${items.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : `<p class="muted">None.</p>`;
    $("compareResults").innerHTML = `
      <p><strong>${esc(data.doc_a.filename)}</strong> vs <strong>${esc(data.doc_b.filename)}</strong></p>
      <p>Word similarity: <strong>${data.word_similarity_pct}%</strong> · Sentence similarity: <strong>${data.sentence_similarity_pct}%</strong> · Shared sentences: ${data.shared_counts.shared_sentences} · Only in first: ${data.shared_counts.only_in_a} · Only in second: ${data.shared_counts.only_in_b}</p>
      <h3>Shared sentences</h3>${li(data.shared_sentences)}
      <h3>Only in ${esc(data.doc_a.filename)}</h3>${li(data.only_in_a)}
      <h3>Only in ${esc(data.doc_b.filename)}</h3>${li(data.only_in_b)}
      <h3>Dates and amounts that differ</h3>
      <p>Dates only in first: ${data.dates_only_in_a.map(esc).join(", ") || "none"}<br>
      Dates only in second: ${data.dates_only_in_b.map(esc).join(", ") || "none"}<br>
      Amounts only in first: ${data.amounts_only_in_a.map(esc).join(", ") || "none"}<br>
      Amounts only in second: ${data.amounts_only_in_b.map(esc).join(", ") || "none"}</p>`;
  } catch (e) { notice(esc(e.message), "error"); }
});

function renderQualitySummary() {
  $("qualitySummary").innerHTML = docs.length
    ? `<table><thead><tr><th>Document</th><th>Quality</th></tr></thead><tbody>${docs.map((d) => `<tr><td>${esc(d.filename)}</td><td>${d.quality_score}/100</td></tr>`).join("")}</tbody></table>`
    : `<p class="muted">No documents yet.</p>`;
}
document.querySelectorAll("[data-export]").forEach((b) => b.addEventListener("click", () => {
  if (!docs.length) { notice("There is nothing to export yet — upload a document first.", "warn"); return; }
  window.location.href = `/api/export?format=${b.dataset.export}`;
}));
$("deleteAllBtn").addEventListener("click", async () => {
  try {
    const data = await api("/api/delete-all", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm: $("deleteConfirm").value.trim() }) });
    notice(esc(data.message)); $("deleteConfirm").value = ""; $("docDetail").hidden = true; await refresh(); renderQualitySummary();
  } catch (e) { notice(esc(e.message), "error"); }
});

refresh();
