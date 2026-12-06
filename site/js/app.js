const result = document.querySelector("#result");
const notice = document.querySelector("#notice");
const noticeList = document.querySelector("#notice-list");
const stats = document.querySelector("#stats");
const form = document.querySelector("#search-form");
const input = document.querySelector("#call");
const submitButton = document.querySelector("#submit");
const exampleButton = document.querySelector("#example-call");

let meta = null;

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

function awardSentence(group) {
  if (group.award_title && group.next_title) {
    return `已达${group.award_title}，距${group.next_title}还差 ${group.remaining} 分`;
  }
  if (group.award_title) return `已达${group.award_title}`;
  if (group.next_title) return `尚未达到${group.next_title}，还差 ${group.remaining} 分`;
  return "暂无奖项目标";
}

function renderGroup(group) {
  const card = element("article", "group");
  card.append(element("h3", "", group.name));
  card.append(element("p", "points", `${group.points} 分`));
  card.append(element("p", "award-line", awardSentence(group)));

  const meter = element("div", "meter");
  const fill = element("div", "meter-fill");
  fill.style.width = `${group.percent}%`;
  meter.append(fill);
  card.append(meter);

  const markers = element("ol", "markers");
  for (const marker of group.markers) {
    const item = element("li", marker.reached ? "reached" : "", `${marker.name} ${marker.points}`);
    markers.append(item);
  }
  card.append(markers);

  if (group.campuses.length) {
    card.append(element("p", "subhead", "已计分校区"));
    const chips = element("ul", "chips");
    for (const campus of group.campuses) {
      chips.append(element("li", "", `${campus.name} ${campus.code}`));
    }
    card.append(chips);
  }

  card.append(element("p", "subhead", "已计入的组合"));
  if (group.credits.length) {
    const list = element("ul", "credits");
    for (const credit of group.credits) list.append(element("li", "", credit));
    card.append(list);
  } else {
    card.append(element("p", "meta-line", "还没有计分记录。"));
  }
  return card;
}

function renderHunter(payload) {
  const wrap = element("div");
  const head = element("div", "call-head");
  head.append(element("h2", "", payload.call));
  head.append(element("p", "", `${payload.qsos.length} 条通联记录`));
  wrap.append(head);

  const groups = element("div", "groups");
  for (const group of payload.groups) groups.append(renderGroup(group));
  wrap.append(groups);

  wrap.append(element("h3", "", "通联记录"));
  if (meta && meta.timezone_note) wrap.append(element("p", "meta-line", meta.timezone_note));

  const tableWrap = element("div", "table-wrap");
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  for (const label of ["时间", "活动电台", "波段 / 模式", "频率", "校区或场次", "发出 / 接收", "计分"]) {
    headRow.append(element("th", "", label));
  }
  thead.append(headRow);
  table.append(thead);

  const tbody = document.createElement("tbody");
  for (const qso of payload.qsos) {
    const row = document.createElement("tr");
    const when = [qso.date, qso.time].filter(Boolean).join(" ");
    const bandMode = [qso.band, qso.mode].filter(Boolean).join(" ");
    const report = `${qso.rst_sent || "—"} / ${qso.rst_rcvd || "—"}`;
    for (const value of [when || "—", qso.activator || "—", bandMode || "—", formatFreq(qso.freq_mhz), qso.place || "—", report]) {
      row.append(element("td", "", value));
    }
    const scoreCell = document.createElement("td");
    scoreCell.append(element("span", qso.scored ? "badge yes" : "badge no", qso.scored ? "计分" : "不计分"));
    const detail = [qso.score_note, qso.comment ? `备注：${qso.comment}` : "", qso.source_file ? `来源：${qso.source_file}` : ""]
      .filter(Boolean)
      .join(" · ");
    if (detail) scoreCell.append(element("span", "detail", detail));
    row.append(scoreCell);
    tbody.append(row);
  }
  table.append(tbody);
  tableWrap.append(table);
  wrap.append(tableWrap);
  showResult(wrap);
}

function renderMessage(text) {
  showResult(element("p", "message", text));
}

async function loadMeta() {
  try {
    const response = await fetch("./data/meta.json", { cache: "no-store" });
    if (!response.ok) throw new Error("missing");
    meta = await response.json();
  } catch {
    stats.textContent = "查询数据还没有生成。维护者运行构建或发布页面后即可查询。";
    return;
  }

  const bits = [`已收录 ${meta.qso_count} 条通联`, `${meta.hunter_count} 个呼号`];
  if (meta.updated_at) bits.push(`更新于 ${meta.updated_at}（北京时间）`);
  stats.textContent = bits.join(" · ");

  if (meta.dataset === "examples" && exampleButton) exampleButton.hidden = false;
  if (meta.provisional_notes && meta.provisional_notes.length && notice && noticeList) {
    clear(noticeList);
    for (const note of meta.provisional_notes) noticeList.append(element("li", "", note));
    notice.hidden = false;
  }
}

async function searchCall(raw) {
  const call = normalizeCall(raw);
  if (call.length < 3) {
    renderMessage("请输入至少 3 位的完整呼号。");
    return;
  }
  submitButton.disabled = true;
  try {
    const response = await fetch(`./data/by-call/${fileId(call)}.json`, { cache: "no-store" });
    if (response.status === 404) {
      if (meta && meta.qso_count === 0) {
        renderMessage("日志还未上传。活动期间，维护者会把通联日志发布到这里。");
      } else {
        renderMessage(`已发布的日志里没有呼号 ${call}。请核对是否与通联时使用的呼号完全一致，包括 /P 等后缀。`);
      }
      return;
    }
    if (!response.ok) throw new Error("bad response");
    renderHunter(await response.json());
  } catch {
    renderMessage("查询数据没有载入。若你是在本地直接打开文件，请改用本地服务器预览。");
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

const params = new URLSearchParams(window.location.search);
if (params.get("call")) {
  input.value = params.get("call");
  searchCall(input.value);
}

loadMeta();
