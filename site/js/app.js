const result = document.querySelector("#result");
const notice = document.querySelector("#notice");
const noticeList = document.querySelector("#notice-list");
const stats = document.querySelector("#stats");
const form = document.querySelector("#search-form");
const input = document.querySelector("#call");
const submitButton = document.querySelector("#submit");
const exampleButton = document.querySelector("#example-call");
const i18n = window.ZJU130;

let meta = null;
let metaState = "loading";
let lastView = null;

function t(key, vars) {
  return i18n.t(key, vars);
}

function toHalfWidth(value) {
  return value
    .replace(/[\uFF01-\uFF5E]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) - 0xFEE0))
    .replace(/\u3000/g, " ");
}

function normalizeCall(value) {
  return toHalfWidth(value).trim().toUpperCase().replace(/\s+/g, "");
}

function fileId(call) {
  return normalizeCall(call).replace(/[^A-Z0-9]/g, "_");
}

function clear(node) {
  node.replaceChildren();
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function showResult(node) {
  clear(result);
  result.append(node);
  result.hidden = false;
}

function formatFreq(value) {
  if (value == null || value === "") return "—";
  const text = Number(value).toFixed(3).replace(/0+$/, "").replace(/\.$/, "");
  return `${text} MHz`;
}

function campusLabel(code) {
  if (!code) return "";
  const name = t(`campus.${code}`);
  return name === `campus.${code}` ? code : `${name} ${code}`;
}

function groupLabel(groupId) {
  if (!groupId) return "";
  const name = t(`group.${groupId}`);
  return name === `group.${groupId}` ? groupId : name;
}

function awardLabel(groupId, awardId) {
  return t(`award.${groupId}.${awardId}`);
}

function awardSentence(group) {
  const next = group.markers.find((marker) => !marker.reached);
  const current = [...group.markers].reverse().find((marker) => marker.reached);
  const currentName = current ? awardLabel(group.id, current.id) : "";
  const nextName = next ? awardLabel(group.id, next.id) : "";
  if (current && next) return t("award.reachedNext", { current: currentName, next: nextName, n: group.remaining });
  if (current) return t("award.reached", { current: currentName });
  if (next) return t("award.pending", { next: nextName, n: group.remaining });
  return t("award.none");
}

function formatCredit(credit) {
  if (typeof credit === "string") return credit;
  if (credit.kind === "rollcall") return t("credit.rollcall", { session: credit.session_id });
  return `${credit.band} · ${credit.mode} · ${campusLabel(credit.campus)}`;
}

function formatPlace(qso) {
  if (qso.kind === "rollcall") {
    return qso.session_id ? t("place.rollcall", { session: qso.session_id }) : t("place.rollcallBare");
  }
  if (qso.campus) return campusLabel(qso.campus);
  return qso.place || "—";
}

function scoreText(qso) {
  if (!qso.score_code) return qso.score_note || "";
  return t(`score.${qso.score_code}`, {
    ...(qso.score_args || {}),
    group: groupLabel(qso.score_group),
  });
}

function renderGroup(group) {
  const card = element("article", "group");
  card.append(element("h3", "", groupLabel(group.id)));
  card.append(element("p", "points", t("points", { n: group.points })));
  card.append(element("p", "award-line", awardSentence(group)));

  const meter = element("div", "meter");
  const fill = element("div", "meter-fill");
  fill.style.width = `${group.percent}%`;
  meter.append(fill);
  card.append(meter);

  const markers = element("ol", "markers");
  for (const marker of group.markers) {
    markers.append(element("li", marker.reached ? "reached" : "", `${t(`marker.${marker.id}`)} ${marker.points}`));
  }
  card.append(markers);

  if (group.campuses.length) {
    card.append(element("p", "subhead", t("sub.campuses")));
    const chips = element("ul", "chips");
    for (const campus of group.campuses) chips.append(element("li", "", campusLabel(campus.code)));
    card.append(chips);
  }

  card.append(element("p", "subhead", t("sub.credits")));
  if (group.credits.length) {
    const list = element("ul", "credits");
    for (const credit of group.credits) list.append(element("li", "", formatCredit(credit)));
    card.append(list);
  } else {
    card.append(element("p", "meta-line", t("sub.none")));
  }
  return card;
}

function renderHunter(payload) {
  lastView = { type: "hunter", payload };
  const wrap = element("div");
  const head = element("div", "call-head");
  head.append(element("h2", "", payload.call));
  head.append(element("p", "", t("qsoCount", { n: payload.qsos.length })));
  wrap.append(head);

  const groups = element("div", "groups");
  for (const group of payload.groups) groups.append(renderGroup(group));
  wrap.append(groups);

  wrap.append(element("h3", "", t("sub.qsos")));
  wrap.append(element("p", "meta-line", t("timezone")));

  const tableWrap = element("div", "table-wrap");
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const key of ["th.time", "th.activator", "th.bandMode", "th.freq", "th.place", "th.rst", "th.score"]) {
    headRow.append(element("th", "", t(key)));
  }
  thead.append(headRow);
  table.append(thead);

  const tbody = document.createElement("tbody");
  for (const qso of payload.qsos) {
    const row = document.createElement("tr");
    const when = [qso.date, qso.time].filter(Boolean).join(" ");
    const bandMode = [qso.band, qso.mode].filter(Boolean).join(" ");
    const report = `${qso.rst_sent || "—"} / ${qso.rst_rcvd || "—"}`;
    for (const value of [when || "—", qso.activator || "—", bandMode || "—", formatFreq(qso.freq_mhz), formatPlace(qso), report]) {
      row.append(element("td", "", value));
    }
    const scoreCell = document.createElement("td");
    scoreCell.append(element("span", qso.scored ? "badge yes" : "badge no", qso.scored ? t("badge.yes") : t("badge.no")));
    const detail = [
      scoreText(qso),
      qso.comment ? t("detail.comment", { text: qso.comment }) : "",
      qso.source_file ? t("detail.source", { file: qso.source_file }) : "",
    ].filter(Boolean).join(" · ");
    if (detail) scoreCell.append(element("span", "detail", detail));
    row.append(scoreCell);
    tbody.append(row);
  }
  table.append(tbody);
  tableWrap.append(table);
  wrap.append(tableWrap);
  showResult(wrap);
}

function renderMessage(key, vars) {
  lastView = { type: "message", key, vars };
  showResult(element("p", "message", t(key, vars)));
}

function renderStats() {
  if (metaState === "loading") {
    stats.textContent = t("stats.loading");
    return;
  }
  if (metaState !== "ready" || !meta) {
    stats.textContent = t("stats.missing");
    return;
  }
  const bits = [t("stats.qso", { n: meta.qso_count }), t("stats.call", { n: meta.hunter_count })];
  if (meta.updated_at) bits.push(t("stats.updated", { time: meta.updated_at }));
  stats.textContent = bits.join(" · ");
}

function renderNotice() {
  if (!notice || !noticeList) return;
  if (metaState === "ready" && meta && meta.provisional_notes && meta.provisional_notes.length) {
    clear(noticeList);
    for (const note of meta.provisional_notes) noticeList.append(element("li", "", note));
    notice.hidden = false;
    return;
  }
  notice.hidden = true;
}

function replay() {
  if (!lastView) return;
  if (lastView.type === "hunter") renderHunter(lastView.payload);
  if (lastView.type === "message") renderMessage(lastView.key, lastView.vars);
}

async function loadMeta() {
  try {
    const response = await fetch("./data/meta.json", { cache: "no-store" });
    if (!response.ok) throw new Error("missing");
    meta = await response.json();
    metaState = "ready";
  } catch {
    meta = null;
    metaState = "missing";
  }
  renderStats();
  renderNotice();
  if (meta && meta.dataset === "examples" && exampleButton) exampleButton.hidden = false;
}

async function searchCall(raw) {
  const call = normalizeCall(raw);
  if (call.length < 3) {
    renderMessage("msg.short");
    return;
  }
  submitButton.disabled = true;
  try {
    const response = await fetch(`./data/by-call/${fileId(call)}.json`, { cache: "no-store" });
    if (response.status === 404) {
      if (meta && meta.qso_count === 0) renderMessage("msg.empty");
      else renderMessage("msg.missing", { call });
      return;
    }
    if (!response.ok) throw new Error("bad response");
    renderHunter(await response.json());
  } catch {
    renderMessage("msg.error");
  } finally {
    submitButton.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  searchCall(input.value);
});

if (exampleButton) {
  exampleButton.addEventListener("click", () => {
    input.value = "ZJU130T";
    searchCall(input.value);
  });
}

document.addEventListener("zju130-lang", () => {
  renderStats();
  renderNotice();
  replay();
});

const params = new URLSearchParams(window.location.search);
if (params.get("call")) {
  input.value = params.get("call");
  searchCall(input.value);
}

loadMeta();
