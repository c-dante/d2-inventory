// Shared by the inventory and scan pages. Each page sets hooks.reload (refetch after a saved fix) and hooks.render
// (redraw after a cancelled edit).
const hooks = { reload: async () => {}, render: () => {} };
const $ = (id) => document.getElementById(id);
const formatTime = (iso) => iso.replace("T", " ").slice(0, 16);

function element(tag, props = {}, children = []) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

// A scan named by its start time from the session folder, e.g. 20261127-133356, and the character it was for.
function scanLabel(session, character) {
  const time = `${session.slice(4, 6)}/${session.slice(6, 8)} ${session.slice(9, 11)}:${session.slice(11, 13)}`;
  return character ? `${time} · ${character}` : time;
}

// Where an item sits, naming the character for a personal stash or inventory.
function pageLabel(item) {
  return item.character ? `${item.page} · ${item.character}` : item.page || "";
}

function isFlagged(mod) {
  return !mod.verified && (mod.modifier === null || mod.in_range === false);
}

function isSuspect(item) {
  return (item.modifiers || []).some(isFlagged);
}

function modifierList(item) {
  return element("ul", { className: "mods" }, (item.modifiers || []).map((mod) => modifierLine(item, mod)));
}

function modifierLine(item, mod) {
  const li = mod.modifier === null
    ? element("li", { textContent: mod.line, title: "no matching modifier" })
    : matchedLine(mod);
  if (isFlagged(mod)) li.classList.add(mod.modifier === null ? "unmatched" : "bad");
  if (mod.ocr_line) {
    li.classList.add("fixed");
    li.title = `corrected by hand from OCR: ${mod.ocr_line}\n${li.title}`;
  } else if (mod.verified) {
    li.classList.add("verified");
    li.title = `confirmed correct by hand${mod.in_range === false ? ", outside the known range" : ""}\n${li.title}`;
  } else if (mod.ocr_values) {
    li.classList.add("repaired");
    li.title = `OCR read ${mod.ocr_values.join(", ")}; repaired to fit the range\n${li.title}`;
  }
  if (isFlagged(mod) || mod.ocr_values) {
    const confirm = element("button", { className: "confirm", type: "button", textContent: "✓", title: "this line is right as shown" });
    confirm.addEventListener("click", (event) => {
      event.stopPropagation();
      saveCorrection(item.tooltip_key, mod.raw, mod.line);
    });
    li.append(" ", confirm);
  }
  li.addEventListener("click", () => editLine(li, item, mod));
  return li;
}

function matchedLine(mod) {
  let valueIndex = 0;
  const parts = mod.modifier.split(/(X)/).map((part) => {
    if (part !== "X") return part;
    const value = mod.values[valueIndex++];
    return element("span", { className: "value", textContent: value ?? "?" });
  });
  const li = element("li", { title: `${mod.line}\nfrom ${mod.source} (match ${mod.score})` }, parts);
  if (mod.ranges && mod.ranges.some(([low, high]) => low !== high)) {
    li.append(" ", element("span", { className: "range", textContent: mod.ranges.map(([low, high]) => low === high ? low : `${low}–${high}`).join(", ") }));
  }
  return li;
}

function editLine(li, item, mod) {
  const input = element("input", { className: "fix", value: mod.line, title: `OCR read: ${mod.raw}\nEnter saves, Escape cancels, empty restores the OCR text` });
  let done = false;
  const finish = (save) => {
    if (done) return;
    done = true;
    if (save) saveCorrection(item.tooltip_key, mod.raw, input.value); else hooks.render();
  };
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") finish(true);
    if (event.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(false));
  input.addEventListener("click", (event) => event.stopPropagation());
  li.replaceChildren(input);
  input.focus();
  input.select();
}

async function saveCorrection(item, raw, text) {
  const response = await fetch("/api/corrections", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ item, raw, text }) });
  if (!response.ok) alert(`correction not saved: ${response.status} ${response.statusText}`);
  await hooks.reload();
}

async function postJson(url, body = {}) {
  const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) alert(`${url} failed: ${response.status} ${response.statusText}`);
  return response.ok ? response.json() : null;
}
