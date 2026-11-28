const REASONS = {
  liveness_missing: "Liveness has not been captured.",
  liveness_failed: "The head turn was not detected.",
  identical_frames: "The two frames are the same image.",
  face_missing: "A face was not found in one of the frames.",
  pose_unchanged: "The face did not turn.",
  face_match_missing: "The portrait has not been matched to a selfie.",
  portrait_not_located: "The portrait on the identity document was not located.",
  face_weak: "The selfie does not match the portrait closely enough.",
  face_uncertain: "The face comparison is not strong enough to approve.",
  face_inconclusive: "The face comparison could not be completed.",
  too_small: "An image is too small. Upload a larger photo.",
  blurry: "An image is blurry. Upload a sharper photo.",
  unreadable: "An image could not be read. Upload it again.",
  pan_mismatch: "The PAN does not match the sample registry.",
  pan_format_invalid: "The PAN format is not valid.",
  document_type_mismatch: "The document type does not match the image.",
  document_expired: "The document is expired.",
  name_below_floor: "The names on the documents do not agree.",
  name_review: "The names need a person to compare them.",
  name_not_read: "A name could not be read from the document.",
  age_out_of_scope: "The date of birth is outside the age range for this account.",
  dob_in_future: "The date of birth is in the future.",
  low_confidence_unchanged: "A low-confidence field was left unchanged.",
  address_incomplete: "The address is incomplete.",
  quality_unavailable: "Image quality could not be scored.",
};

const message = document.querySelector("#message");
const reading = document.querySelector("#reading");

function session() {
  return {
    id: sessionStorage.getItem("kyc_application_id") || "",
    token: sessionStorage.getItem("kyc_access_token") || "",
  };
}

function saveSession(created) {
  sessionStorage.setItem("kyc_application_id", created.id);
  sessionStorage.setItem("kyc_access_token", created.access_token);
}

function show(error) {
  message.textContent = error ? error.message || String(error) : "";
}

document.querySelector("#create").addEventListener("click", async () => {
  show();
  try {
    saveSession(await api("/api/applications", { method: "POST", json: { product: "savings" } }));
    await render();
  } catch (error) {
    show(error);
  }
});

document.querySelector("#accepted").addEventListener("change", (event) => {
  document.querySelector("#continue").disabled = !event.target.checked;
});

document.querySelector("#continue").addEventListener("click", async () => {
  const current = session();
  show();
  try {
    await api(`/api/applications/${current.id}/consent`, {
      method: "POST",
      token: current.token,
      json: { consent_version: "consent.v1", accepted: true },
    });
    await render();
  } catch (error) {
    show(error);
  }
});

document.querySelector("#store-pan").addEventListener("click", () => storeFile("pan", "pan", "#pan-file"));
document.querySelector("#store-ovd").addEventListener("click", () => {
  storeFile("ovd", document.querySelector("#ovd-type").value, "#ovd-file");
});
document.querySelector("#store-selfie").addEventListener("click", () => storeFile("selfie", "selfie", "#selfie-file"));
document.querySelector("#store-turn").addEventListener("click", () => {
  storeFile("liveness_secondary", "liveness_secondary", "#turn-file");
});
document.querySelector("#capture-straight").addEventListener("click", () => capture("selfie", "selfie"));
document.querySelector("#capture-turn").addEventListener("click", () => capture("liveness_secondary", "liveness_secondary"));

document.querySelector("#profile").addEventListener("submit", async (event) => {
  event.preventDefault();
  const current = session();
  const form = event.currentTarget;
  const profile = {
    full_name: form.full_name.value,
    date_of_birth: form.date_of_birth.value,
    gender: form.gender.value,
    pan: form.pan.value,
    ovd_type: form.ovd_type.value,
    ovd_number: form.ovd_number.value,
    address: form.address.value,
  };
  show();
  try {
    await api(`/api/applications/${current.id}/confirmation`, {
      method: "PUT",
      token: current.token,
      json: profile,
    });
    await render();
  } catch (error) {
    show(error);
  }
});

document.querySelector("#submit").addEventListener("click", async () => {
  const current = session();
  show();
  reading.textContent = "Submitting the case.";
  try {
    await api(`/api/applications/${current.id}/submit`, { method: "POST", token: current.token });
    for (let attempt = 0; attempt < 30; attempt += 1) {
      const application = await api(`/api/applications/${current.id}`, { token: current.token });
      if (application.status !== "processing") {
        break;
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
    await render();
  } catch (error) {
    show(error);
  } finally {
    reading.textContent = "";
  }
});

async function storeFile(slot, declaredType, selector) {
  const file = document.querySelector(selector).files[0];
  if (!file) {
    show(new Error("Choose an image first."));
    return;
  }
  await upload(slot, declaredType, file);
}

async function capture(slot, declaredType) {
  const video = document.querySelector("#camera");
  if (!video.videoWidth) {
    show(new Error("The camera is not ready. Use an image file instead."));
    return;
  }
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video, 0, 0);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
  const file = new File([blob], `${slot}.jpg`, { type: "image/jpeg" });
  await upload(slot, declaredType, file);
}

async function upload(slot, declaredType, file) {
  const current = session();
  const body = new FormData();
  body.set("slot", slot);
  body.set("declared_type", declaredType);
  body.set("file", file, file.name);
  show();
  reading.textContent = "Reading the document";
  try {
    await api(`/api/applications/${current.id}/documents`, {
      method: "POST",
      token: current.token,
      body,
    });
    await render();
  } catch (error) {
    show(error);
  } finally {
    reading.textContent = "";
  }
}

function fileTable(documents) {
  const table = document.createElement("table");
  const head = document.createElement("tr");
  ["Slot", "Type", "Bytes", "Quality"].forEach((name) => head.append(el("th", name)));
  table.append(head);
  if (!documents.length) {
    const row = document.createElement("tr");
    const cell = el("td", "No document is stored yet.");
    cell.colSpan = 4;
    row.append(cell);
    table.append(row);
    return table;
  }
  documents.forEach((item) => {
    const row = document.createElement("tr");
    row.append(el("td", item.slot));
    row.append(el("td", item.declared_type));
    row.append(el("td", String(item.byte_size)));
    row.append(el("td", (item.quality || {}).reason || ""));
    table.append(row);
  });
  return table;
}

function parsedTable(documents) {
  const table = document.createElement("table");
  const head = document.createElement("tr");
  ["Document", "Field", "Value", "Confidence"].forEach((name) => head.append(el("th", name)));
  table.append(head);
  let rows = 0;
  documents.forEach((item) => {
    const fields = ((item.parsed || {}).fields) || {};
    Object.entries(fields).forEach(([name, fieldValue]) => {
      const value = (fieldValue || {}).value || "";
      if (!value) {
        return;
      }
      const confidence = (fieldValue || {}).confidence || "low";
      const row = document.createElement("tr");
      row.append(el("td", item.slot));
      row.append(el("td", name));
      row.append(el("td", value));
      row.append(el("td", confidence));
      if (confidence === "low") {
        row.className = "message";
      }
      table.append(row);
      rows += 1;
    });
  });
  if (!rows) {
    return el("p", "No fields were read. Type them below. Nothing is invented for you.");
  }
  return table;
}

function prefill(application, parsedDocuments) {
  const saved = application.confirmed_profile || {};
  const bySlot = {};
  parsedDocuments.forEach((item) => {
    if (item.valid && item.parsed) {
      bySlot[item.slot] = item.parsed;
    }
  });
  const valueOf = (slot, name) => ((((bySlot[slot] || {}).fields || {})[name] || {}).value) || "";
  const ovd = (application.current_documents || []).find((item) => item.slot === "ovd");
  const values = {
    full_name: saved.full_name || valueOf("pan", "full_name") || valueOf("ovd", "full_name"),
    date_of_birth: saved.date_of_birth || valueOf("pan", "date_of_birth") || valueOf("ovd", "date_of_birth"),
    gender: saved.gender || valueOf("pan", "gender") || valueOf("ovd", "gender"),
    pan: saved.pan || valueOf("pan", "document_number"),
    ovd_number: saved.ovd_number || valueOf("ovd", "document_number"),
    address: saved.address || valueOf("ovd", "address"),
    ovd_type: saved.ovd_type || (ovd ? ovd.declared_type : "passport"),
  };
  Object.entries(values).forEach(([name, value]) => {
    const input = document.querySelector(`#${name}`);
    if (input && document.activeElement !== input) {
      input.value = value || "";
    }
  });
}

function statusCopy(application) {
  const status = application.status;
  const lines = [`Status: ${status}`];
  if (status === "approved") {
    const flag = application.ready_for_account_opening ? "true" : "false";
    lines.push(
      `Approved. Reference ${application.reference_code}. ready_for_account_opening is ${flag}. This sample still does not open a bank account.`,
    );
  }
  if (status === "in_review") {
    lines.push("Submitted for review. A person still has to look at this case. It does not open a bank account.");
  }
  if (status === "declined") {
    lines.push("A reviewer declined this case. Further uploads are closed. It does not open a bank account.");
  }
  if (status === "verification_unavailable") {
    lines.push("Verification could not finish. You can submit again. The case was not approved.");
  }
  return lines.join(" ");
}

async function render() {
  const current = session();
  document.querySelector("#start").hidden = Boolean(current.id);
  document.querySelector("#case").hidden = !current.id;
  if (!current.id) {
    return;
  }
  const application = await api(`/api/applications/${current.id}`, { token: current.token });
  document.querySelector("#reference").textContent = application.reference_code;
  document.querySelector("#status").textContent = statusCopy(application);
  const collecting = application.status === "collecting" || application.status === "recapture_required";
  document.querySelector("#consent").hidden = application.status !== "draft";
  document.querySelector("#collect").hidden = !collecting;
  document.querySelector("#locked").hidden = collecting || application.status === "draft";
  const files = fileTable(application.current_documents || []);
  document.querySelector("#files").replaceChildren(files);
  document.querySelector("#locked-files").replaceChildren(fileTable(application.current_documents || []));
  const requested = application.recapture_slots || [];
  const qualitySlots = (application.current_documents || [])
    .filter((item) => (item.quality || {}).outcome === "recapture")
    .map((item) => item.slot);
  const named = (requested.length ? requested : qualitySlots).join(", ");
  document.querySelector("#recapture").textContent = application.status === "recapture_required"
    ? `Upload a new photo for ${named || "the image that failed"}. The case was not approved. ${application.reviewer_note || ""}`
    : "";
  if (collecting) {
    const extractions = await api(`/api/applications/${current.id}/extractions`, { token: current.token });
    const documents = extractions.documents || [];
    document.querySelector("#parsed").replaceChildren(parsedTable(documents));
    const slots = new Set((application.current_documents || []).map((item) => item.slot));
    document.querySelector("#confirm").hidden = !(slots.has("pan") && slots.has("ovd"));
    prefill(application, documents);
    const ready = application.confirmed_profile
      && ["pan", "ovd", "selfie", "liveness_secondary"].every((slot) => slots.has(slot));
    document.querySelector("#submit").disabled = !ready;
    startCamera();
  }
  (application.reasons || []).forEach((reason) => {
    document.querySelector("#status").append(` ${REASONS[reason.code] || reason.code.replaceAll("_", " ")} (${reason.severity}).`);
  });
}

async function startCamera() {
  const video = document.querySelector("#camera");
  if (video.srcObject || !navigator.mediaDevices) {
    return;
  }
  try {
    video.srcObject = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 720 } },
    });
  } catch (_error) {
    video.replaceWith(el("p", "The camera is unavailable. Use the image files below.", "muted"));
  }
}

render().catch(show);
