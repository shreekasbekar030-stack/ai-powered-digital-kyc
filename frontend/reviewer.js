const message = document.querySelector("#message");
let openId = sessionStorage.getItem("kyc_review_case_id") || "";
let imageUrls = [];

function key() {
  return sessionStorage.getItem("kyc_reviewer_key") || "";
}

function show(error) {
  message.textContent = error ? error.message || String(error) : "";
}

document.querySelector("#use-key").addEventListener("click", () => {
  sessionStorage.setItem("kyc_reviewer_key", document.querySelector("#reviewer-key").value.trim());
  openId = "";
  sessionStorage.removeItem("kyc_review_case_id");
  render().catch(show);
});

document.querySelector("#open-case").addEventListener("click", () => {
  openId = document.querySelector("#case-select").value;
  sessionStorage.setItem("kyc_review_case_id", openId);
  render().catch(show);
});

document.querySelector("#note").addEventListener("input", updateActions);
document.querySelectorAll("fieldset input").forEach((box) => box.addEventListener("change", updateActions));

document.querySelector("#approve").addEventListener("click", () => act("approve", []));
document.querySelector("#recapture").addEventListener("click", () => act("recapture", selectedSlots()));
document.querySelector("#decline").addEventListener("click", () => act("decline", []));
document.querySelector("#ask").addEventListener("click", ask);
document.querySelector("#delete").addEventListener("click", removeCase);

function selectedSlots() {
  return [...document.querySelectorAll("fieldset input:checked")].map((box) => box.value);
}

function updateActions() {
  const status = document.querySelector("#case").dataset.status || "";
  const high = document.querySelector("#case").dataset.high === "true";
  const note = document.querySelector("#note").value.trim();
  const slots = selectedSlots();
  document.querySelector("#approve").disabled = status !== "in_review" || (high && !note);
  document.querySelector("#recapture").disabled = status !== "in_review" || !note || !slots.length;
  document.querySelector("#decline").disabled = !["in_review", "verification_unavailable"].includes(status) || !note;
}

async function act(action, slots) {
  show();
  try {
    await api(`/api/review/applications/${openId}/actions`, {
      method: "POST",
      reviewerKey: key(),
      json: { action, note: document.querySelector("#note").value.trim(), slots },
    });
    await render();
  } catch (error) {
    show(error);
  }
}

async function ask() {
  show();
  try {
    const result = await api("/api/review/copilot", {
      method: "POST",
      reviewerKey: key(),
      json: { application_id: openId, question: document.querySelector("#question").value },
    });
    document.querySelector("#answer").textContent = result.answer;
    const list = document.createElement("div");
    (result.citations || []).forEach((citation) => {
      list.append(el("p", `${citation.file} — ${citation.heading}`, "muted"));
    });
    document.querySelector("#citations").replaceChildren(list);
  } catch (error) {
    show(error);
  }
}

async function removeCase() {
  show();
  try {
    await api(`/api/applications/${openId}`, { method: "DELETE", reviewerKey: key() });
    openId = "";
    sessionStorage.removeItem("kyc_review_case_id");
    await render();
  } catch (error) {
    show(error);
  }
}

function pairs(record) {
  const table = document.createElement("table");
  const entries = Object.entries(record || {}).filter(([name]) => name !== "confirmed_at");
  if (!entries.length) {
    return el("p", "No fields are stored.", "muted");
  }
  entries.forEach(([name, value]) => {
    const row = document.createElement("tr");
    row.append(el("td", name));
    row.append(el("td", value == null ? "" : String(value)));
    table.append(row);
  });
  return table;
}

function extractionTable(documents) {
  const table = document.createElement("table");
  let rows = 0;
  documents.forEach((item) => {
    const fields = ((item.extraction || {}).fields) || {};
    Object.entries(fields).forEach(([name, fieldValue]) => {
      const value = (fieldValue || {}).value || "";
      if (!value) {
        return;
      }
      const row = document.createElement("tr");
      row.append(el("td", item.slot));
      row.append(el("td", name));
      row.append(el("td", value));
      table.append(row);
      rows += 1;
    });
  });
  return rows ? table : el("p", "No original extraction is stored.", "muted");
}

async function render() {
  const reviewerKey = key();
  document.querySelector("#desk").hidden = !reviewerKey;
  if (!reviewerKey) {
    return;
  }
  document.querySelector("#reviewer-key").value = reviewerKey;
  const counts = await api("/api/review/counts", { reviewerKey });
  const countBox = document.querySelector("#counts");
  countBox.replaceChildren();
  ["in_review", "approved", "declined", "recapture_required"].forEach((status) => {
    const item = el("div");
    item.append(el("strong", String((counts.by_status || {})[status] || 0)));
    item.append(status);
    countBox.append(item);
  });
  const median = counts.median_run_seconds == null ? "n/a" : `${Number(counts.median_run_seconds).toFixed(1)}s`;
  document.querySelector("#count-notes").textContent =
    `Completed runs routed to approve: ${Math.round((counts.route_approve_share || 0) * 100)}%. ` +
    `Reviewer approvals that override a check: ${Math.round((counts.override_share || 0) * 100)}%. ` +
    `Median completed run: ${median}.`;
  const queue = await api("/api/review/queue", { reviewerKey });
  const cases = queue.cases || [];
  const select = document.querySelector("#case-select");
  select.replaceChildren();
  const queueBox = document.querySelector("#queue");
  if (!cases.length) {
    queueBox.replaceChildren(el("p", "The queue is empty."));
  } else {
    const table = document.createElement("table");
    const head = document.createElement("tr");
    ["Reference", "Waiting since", "High severity"].forEach((name) => head.append(el("th", name)));
    table.append(head);
    cases.forEach((item) => {
      const row = document.createElement("tr");
      row.append(el("td", item.reference_code));
      row.append(el("td", item.waiting_since));
      row.append(el("td", (item.high_severity_codes || []).join(", ")));
      table.append(row);
      const option = el("option", item.reference_code);
      option.value = item.id;
      select.append(option);
    });
    queueBox.replaceChildren(table);
  }
  document.querySelector("#case").hidden = !openId;
  if (!openId) {
    return;
  }
  const detail = await api(`/api/review/applications/${openId}`, { reviewerKey });
  document.querySelector("#case-title").textContent = `${detail.reference_code} · ${detail.status}`;
  document.querySelector("#case").dataset.status = detail.status;
  const high = (detail.checks || []).some((item) => item.severity === "high");
  document.querySelector("#case").dataset.high = String(high);
  imageUrls.forEach((url) => URL.revokeObjectURL(url));
  imageUrls = [];
  const images = document.createElement("div");
  for (const item of detail.documents || []) {
    const block = el("figure");
    block.append(el("figcaption", `${item.slot} · ${item.declared_type}`));
    try {
      const blob = await api(item.content_url, { reviewerKey });
      const url = URL.createObjectURL(blob);
      imageUrls.push(url);
      const image = document.createElement("img");
      image.className = "preview";
      image.alt = item.slot;
      image.src = url;
      block.append(image);
    } catch (error) {
      block.append(el("p", error.message, "message"));
    }
    images.append(block);
  }
  document.querySelector("#images").replaceChildren(images);
  document.querySelector("#confirmed").replaceChildren(pairs(detail.confirmed_profile));
  document.querySelector("#extraction").replaceChildren(extractionTable(detail.documents || []));
  const reasons = (detail.checks || [])
    .filter((item) => ["fail", "unavailable", "recapture"].includes(item.outcome))
    .sort((left, right) => ({ high: 0, normal: 1, info: 2 }[left.severity] ?? 9) - ({ high: 0, normal: 1, info: 2 }[right.severity] ?? 9));
  const reasonBox = document.createElement("div");
  if (!reasons.length) {
    reasonBox.append(el("p", "No failing check on the latest run.", "muted"));
  }
  reasons.forEach((reason) => reasonBox.append(el("p", `${reason.code} (${reason.severity})`)));
  document.querySelector("#reasons").replaceChildren(reasonBox);
  const timeline = document.createElement("div");
  (detail.timeline || []).forEach((event) => {
    timeline.append(el("p", `${event.actor_type} · ${event.event_type} · ${event.created_at}`));
  });
  document.querySelector("#timeline").replaceChildren(timeline);
  updateActions();
}

render().catch(show);
