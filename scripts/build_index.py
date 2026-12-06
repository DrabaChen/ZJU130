#!/usr/bin/env python3
"""把 logs/ 中的通联日志编译成静态查询页使用的 JSON。

只使用 Python 标准库。正式发布读 logs/ 根目录和 activators/roster.csv；
logs/examples/ 与 activators/examples/ 仅供 --examples 与 --self-check 使用。
活动电台一览只来自名册，不从日志呼号里提取。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "rules" / "scoring.json"
LOG_DIR = ROOT / "logs"
EXAMPLE_DIR = LOG_DIR / "examples"
ACTIVATOR_DIR = ROOT / "activators"
ACTIVATOR_ROSTER = ACTIVATOR_DIR / "roster.csv"
ACTIVATOR_EXAMPLE = ACTIVATOR_DIR / "examples" / "roster.csv"
SITE_DATA = ROOT / "site" / "data"
REPORT_PATH = ROOT / "build" / "import-report.json"

CALL_RE = re.compile(r"^[A-Z0-9]+(?:/[A-Z0-9]+)*$")
ADIF_TAG_RE = re.compile(
    br"<([A-Za-z][A-Za-z0-9_]*)(?::(\d+)(?::[A-Za-z])?)?>",
    re.IGNORECASE,
)
CAMPUS_IN_TEXT_RE = re.compile(
    r"(?:CAMPUS|校区)\s*[=:：]\s*([A-Za-z0-9\u4e00-\u9fff]{2,8})",
    re.IGNORECASE,
)
SESSION_IN_TEXT_RE = re.compile(
    r"(?:SESSION|场次|点名)\s*[=:：]\s*([A-Za-z0-9][A-Za-z0-9._-]*)",
    re.IGNORECASE,
)

COLUMN_ALIASES = {
    "qso_date": "qso_date",
    "date": "qso_date",
    "日期": "qso_date",
    "time_on": "time_on",
    "time": "time_on",
    "时间": "time_on",
    "activator": "activator",
    "station_callsign": "activator",
    "my_call": "activator",
    "活动电台": "activator",
    "hunter": "hunter",
    "call": "hunter",
    "呼号": "hunter",
    "band": "band",
    "波段": "band",
    "freq_mhz": "freq_mhz",
    "freq": "freq_mhz",
    "frequency": "freq_mhz",
    "频率": "freq_mhz",
    "mode": "mode",
    "模式": "mode",
    "rst_sent": "rst_sent",
    "发出": "rst_sent",
    "rst_rcvd": "rst_rcvd",
    "接收": "rst_rcvd",
    "campus": "campus",
    "校区": "campus",
    "校区编号": "campus",
    "kind": "kind",
    "类型": "kind",
    "session_id": "session_id",
    "session": "session_id",
    "场次": "session_id",
    "comment": "comment",
    "备注": "comment",
    "notes": "comment",
}

KIND_ALIASES = {
    "": "qso",
    "qso": "qso",
    "contact": "qso",
    "通联": "qso",
    "普通": "qso",
    "rollcall": "rollcall",
    "点名": "rollcall",
    "repeater": "repeater",
    "rpt": "repeater",
    "中继": "repeater",
}

BAND_ALIASES = {
    "2": "2m",
    "2m": "2m",
    "144": "2m",
    "6": "6m",
    "6m": "6m",
    "50": "6m",
    "10": "10m",
    "10m": "10m",
    "28": "10m",
    "12": "12m",
    "12m": "12m",
    "15": "15m",
    "15m": "15m",
    "21": "15m",
    "17": "17m",
    "17m": "17m",
    "20": "20m",
    "20m": "20m",
    "14": "20m",
    "30": "30m",
    "30m": "30m",
    "40": "40m",
    "40m": "40m",
    "7": "40m",
    "60": "60m",
    "60m": "60m",
    "80": "80m",
    "80m": "80m",
    "75": "80m",
    "75m": "80m",
    "160": "160m",
    "160m": "160m",
    "70cm": "70cm",
    "70": "70cm",
    "430": "70cm",
}


@dataclass
class Qso:
    hunter: str
    activator: str
    date: str
    time: str
    band: str
    freq_mhz: float | None
    mode: str
    mode_raw: str
    rst_sent: str
    rst_rcvd: str
    campus: str
    campus_raw: str
    kind: str
    session_id: str
    comment: str
    source_file: str
    source_index: int
    include: bool = True
    skip_reason: str = ""
    scored: bool = False
    score_group: str = ""
    score_note: str = ""
    score_code: str = ""
    score_args: dict = field(default_factory=dict)
    blocks_publish: bool = False
    warnings: list[str] = field(default_factory=list)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def load_rules() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


def to_halfwidth(value: str) -> str:
    chars: list[str] = []
    for ch in value:
        code = ord(ch)
        if code == 0x3000:
            chars.append(" ")
        elif 0xFF01 <= code <= 0xFF5E:
            chars.append(chr(code - 0xFEE0))
        else:
            chars.append(ch)
    return "".join(chars)


def normalize_call(value: str) -> str:
    return re.sub(r"\s+", "", to_halfwidth(value).strip().upper())


def file_id(call: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", normalize_call(call))


def parse_date(value: str) -> str:
    text = to_halfwidth(value).strip()
    if not text:
        return ""
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def parse_time(value: str) -> tuple[str, str | None]:
    text = to_halfwidth(value).strip()
    if not text:
        return "", None
    digits = text.replace(":", "").replace(".", "")
    if not digits.isdigit():
        return "", "时间无法识别"
    if len(digits) == 3:
        digits = digits.zfill(4)
    if len(digits) == 4:
        digits += "00"
    elif len(digits) == 5:
        digits = digits.zfill(6)
    elif len(digits) >= 6:
        digits = digits[:6]
    else:
        return "", "时间无法识别"
    hour, minute, second = int(digits[0:2]), int(digits[2:4]), int(digits[4:6])
    if hour > 23 or minute > 59 or second > 59:
        return "", "时间无法识别"
    return f"{hour:02d}:{minute:02d}:{second:02d}", None


def parse_freq_mhz(value: str) -> float | None:
    text = to_halfwidth(value).strip().replace(" ", "")
    if not text:
        return None
    text = text.replace("mhz", "").replace("MHZ", "").replace("MHz", "")
    if text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    if number <= 0:
        return None
    if number >= 1_000_000:
        return number / 1_000_000
    if number >= 1000:
        return number / 1000
    return number


def canonical_band(raw: str) -> str:
    text = to_halfwidth(raw).strip().lower().replace(" ", "").replace("mhz", "")
    if not text:
        return ""
    if text in BAND_ALIASES:
        return BAND_ALIASES[text]
    if re.fullmatch(r"\d+(?:m|cm)", text):
        return text
    return ""


def band_from_freq(freq: float | None, rules: dict) -> str:
    if freq is None:
        return ""
    for item in rules["band_from_freq_mhz"]:
        if item["min"] <= freq <= item["max"]:
            return item["band"]
    return ""


def campus_lookup(rules: dict) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for campus in rules["campuses"]:
        code = campus["code"].upper()
        name = campus["name"]
        lookup[code] = code
        lookup[name] = code
        lookup[name.removesuffix("校区")] = code
    return lookup


def normalize_campus(value: str, lookup: dict[str, str]) -> str:
    text = to_halfwidth(value).strip()
    if not text:
        return ""
    upper = text.upper()
    if upper in lookup:
        return lookup[upper]
    if text in lookup:
        return lookup[text]
    short = text.removesuffix("校区")
    return lookup.get(short, "")


def normalize_kind(value: str) -> str:
    text = to_halfwidth(value).strip().lower()
    return KIND_ALIASES.get(text, "")


def fold_mode(value: str, rules: dict) -> tuple[str, str]:
    raw = to_halfwidth(value).strip().upper()
    if not raw:
        return "", ""
    folded = str(rules.get("mode_fold", {}).get(raw, raw))
    return folded, raw


def group_by_id(rules: dict) -> dict[str, dict]:
    return {group["id"]: group for group in rules["groups"]}


def band_group(band: str, rules: dict) -> str:
    for group in rules["groups"]:
        if band in group["bands"]:
            return group["id"]
    return ""


def blank_qso(source_file: str, source_index: int) -> Qso:
    return Qso(
        hunter="",
        activator="",
        date="",
        time="",
        band="",
        freq_mhz=None,
        mode="",
        mode_raw="",
        rst_sent="",
        rst_rcvd="",
        campus="",
        campus_raw="",
        kind="qso",
        session_id="",
        comment="",
        source_file=source_file,
        source_index=source_index,
    )


def apply_common_fields(qso: Qso, raw: dict[str, str], rules: dict) -> None:
    lookup = campus_lookup(rules)
    qso.hunter = normalize_call(raw.get("hunter", ""))
    qso.activator = normalize_call(raw.get("activator", ""))
    qso.date = parse_date(raw.get("qso_date", ""))
    qso.time, time_error = parse_time(raw.get("time_on", ""))
    if time_error:
        qso.warnings.append(time_error)
    qso.freq_mhz = parse_freq_mhz(raw.get("freq_mhz", ""))
    qso.band = canonical_band(raw.get("band", "")) or band_from_freq(qso.freq_mhz, rules)
    qso.mode, qso.mode_raw = fold_mode(raw.get("mode", ""), rules)
    qso.rst_sent = to_halfwidth(raw.get("rst_sent", "")).strip()
    qso.rst_rcvd = to_halfwidth(raw.get("rst_rcvd", "")).strip()
    qso.comment = to_halfwidth(raw.get("comment", "")).strip()
    qso.campus_raw = to_halfwidth(raw.get("campus", "")).strip()
    qso.campus = normalize_campus(qso.campus_raw, lookup)
    kind = normalize_kind(raw.get("kind", ""))
    qso.kind = kind or "qso"
    if raw.get("kind", "").strip() and not kind:
        qso.warnings.append("类型无法识别，已按普通通联处理")
    session = to_halfwidth(raw.get("session_id", "")).strip().upper()
    qso.session_id = session

    if not qso.campus and qso.comment:
        match = CAMPUS_IN_TEXT_RE.search(qso.comment)
        if match:
            qso.campus_raw = match.group(1)
            qso.campus = normalize_campus(match.group(1), lookup)
        else:
            bare = normalize_campus(qso.comment, lookup)
            if bare:
                qso.campus_raw = qso.comment
                qso.campus = bare
    if not qso.session_id and qso.comment:
        match = SESSION_IN_TEXT_RE.search(qso.comment)
        if match:
            qso.session_id = match.group(1).upper()


def finalize_inclusion(qso: Qso) -> None:
    if not qso.hunter:
        qso.include = False
        qso.skip_reason = "缺少应答呼号"
        qso.blocks_publish = True
        return
    if not CALL_RE.fullmatch(qso.hunter):
        qso.include = False
        qso.skip_reason = "应答呼号含有无法识别的字符"
        qso.blocks_publish = True
        return
    if qso.activator and not CALL_RE.fullmatch(qso.activator):
        qso.include = False
        qso.skip_reason = "活动电台呼号含有无法识别的字符"
        qso.blocks_publish = True
        return
    if not qso.date:
        qso.include = False
        qso.skip_reason = "日期无法识别"
        qso.blocks_publish = True


def rows_from_mapping(raw: dict[str, str], source_file: str, source_index: int, rules: dict) -> Qso:
    qso = blank_qso(source_file, source_index)
    apply_common_fields(qso, raw, rules)
    finalize_inclusion(qso)
    return qso


def read_csv(path: Path, rules: dict) -> tuple[list[Qso], str | None]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return [], "CSV 不是 UTF-8 编码"
    reader = csv.DictReader(text.splitlines())
    if not reader.fieldnames:
        return [], "CSV 没有表头"
    mapped_fields = []
    for name in reader.fieldnames:
        key = to_halfwidth(name or "").strip().lower()
        mapped_fields.append(COLUMN_ALIASES.get(key, ""))
    if "hunter" not in mapped_fields or "qso_date" not in mapped_fields:
        return [], "CSV 至少需要呼号（hunter/call/呼号）和日期（qso_date/date/日期）两列"
    records: list[Qso] = []
    for index, row in enumerate(reader, start=2):
        if row is None or not any((value or "").strip() for value in row.values()):
            continue
        raw = {canonical: "" for canonical in set(COLUMN_ALIASES.values())}
        for original, value in row.items():
            key = to_halfwidth(original or "").strip().lower()
            canonical = COLUMN_ALIASES.get(key)
            if canonical:
                raw[canonical] = value or ""
        records.append(rows_from_mapping(raw, path.name, index, rules))
    return records, None


def decode_adif_value(raw: bytes) -> str:
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def read_adif(path: Path, rules: dict) -> tuple[list[Qso], str | None]:
    try:
        blob = path.read_bytes()
    except OSError as exc:
        return [], f"无法读取文件：{exc}"
    if blob.startswith(b"\xef\xbb\xbf"):
        blob = blob[3:]
    header_end = re.search(br"<eoh>", blob, flags=re.IGNORECASE)
    body = blob[header_end.end() :] if header_end else blob
    records: list[dict[str, str]] = []
    current: dict[str, str] = {}
    pos = 0
    length = len(body)
    while pos < length:
        if body[pos : pos + 1] != b"<":
            pos += 1
            continue
        match = ADIF_TAG_RE.match(body, pos)
        if not match:
            pos += 1
            continue
        name = match.group(1).decode("ascii").upper()
        size_text = match.group(2)
        pos = match.end()
        if size_text is None:
            if name == "EOR" and current:
                records.append(current)
                current = {}
            continue
        size = int(size_text)
        value = decode_adif_value(body[pos : pos + size])
        pos += size
        if name == "EOR":
            if current:
                records.append(current)
                current = {}
            continue
        current[name] = value
    if current:
        records.append(current)

    parsed: list[Qso] = []
    lookup = campus_lookup(rules)
    for index, record in enumerate(records, start=1):
        sig_info = record.get("MY_SIG_INFO", "").strip()
        kind = record.get("APP_ZJU130_KIND", "")
        session = record.get("APP_ZJU130_SESSION", "")
        campus = record.get("APP_ZJU130_CAMPUS", "")
        if not kind and sig_info.upper().startswith("RC:"):
            kind = "rollcall"
            session = session or sig_info.split(":", 1)[1]
        if not campus and sig_info and normalize_campus(sig_info, lookup):
            campus = sig_info
        if not kind and record.get("PROP_MODE", "").upper() == "RPT":
            kind = "repeater"
        comment = record.get("COMMENT") or record.get("NOTES") or ""
        raw = {
            "hunter": record.get("CALL", ""),
            "activator": record.get("STATION_CALLSIGN") or record.get("OPERATOR") or "",
            "qso_date": record.get("QSO_DATE", ""),
            "time_on": record.get("TIME_ON", ""),
            "band": record.get("BAND", ""),
            "freq_mhz": record.get("FREQ", ""),
            "mode": record.get("SUBMODE") or record.get("MODE") or "",
            "rst_sent": record.get("RST_SENT", ""),
            "rst_rcvd": record.get("RST_RCVD", ""),
            "campus": campus,
            "kind": kind,
            "session_id": session,
            "comment": comment,
        }
        qso = rows_from_mapping(raw, path.name, index, rules)
        my_sig = record.get("MY_SIG", "").strip().upper()
        if my_sig and my_sig != "ZJU130":
            qso.warnings.append(f"MY_SIG 为 {my_sig}，不是 ZJU130")
        parsed.append(qso)
    return parsed, None


def load_logs(paths: list[Path], rules: dict) -> tuple[list[Qso], list[dict]]:
    qsos: list[Qso] = []
    files: list[dict] = []
    for path in paths:
        suffix = path.suffix.lower()
        if suffix == ".csv":
            records, error = read_csv(path, rules)
        elif suffix in {".adi", ".adif"}:
            records, error = read_adif(path, rules)
        else:
            continue
        files.append(
            {
                "name": path.name,
                "records": len(records),
                "error": error,
            }
        )
        if error:
            continue
        qsos.extend(records)
    return qsos, files


def dedup_key(qso: Qso) -> tuple:
    if qso.kind == "rollcall":
        return (qso.hunter, qso.activator, qso.date, qso.time, "rollcall", qso.session_id)
    return (
        qso.hunter,
        qso.activator,
        qso.date,
        qso.time,
        qso.kind,
        qso.band,
        qso.mode,
        qso.campus,
    )


def dedup(qsos: list[Qso]) -> tuple[list[Qso], int]:
    seen: set[tuple] = set()
    kept: list[Qso] = []
    merged = 0
    ordered = sorted(qsos, key=lambda item: (item.source_file, item.source_index))
    for qso in ordered:
        if not qso.include:
            kept.append(qso)
            continue
        key = dedup_key(qso)
        if key in seen:
            merged += 1
            continue
        seen.add(key)
        kept.append(qso)
    return kept, merged


def activator_allowed(qso: Qso, rules: dict) -> bool:
    policy = rules.get("activators") or {}
    if not policy.get("enforce"):
        return True
    allowed = {normalize_call(call) for call in policy.get("calls", [])}
    return bool(qso.activator) and qso.activator in allowed


def classify(qso: Qso, rules: dict, seen: dict[str, set[tuple]]) -> None:
    """给一条已收录通联写入计分结论。规则性不计分不拦截发布。"""
    qso.scored = False
    qso.score_group = ""
    qso.score_note = ""
    qso.score_code = ""
    qso.score_args = {}
    qso.blocks_publish = False
    groups = group_by_id(rules)
    if not qso.activator:
        qso.score_note = "缺少活动电台呼号，未计分"
        qso.score_code = "missing_activator"
        qso.blocks_publish = True
        return
    if not activator_allowed(qso, rules):
        qso.score_note = "活动电台不在名册中，未计分"
        qso.score_code = "activator_not_listed"
        qso.blocks_publish = True
        return
    if rules.get("date_window_enforced", True):
        start = rules["event"]["start_date"]
        end = rules["event"]["end_date"]
        if qso.date < start or qso.date > end:
            qso.score_note = f"不在活动时间（{start} 至 {end}），未计分"
            qso.score_code = "outside_window"
            qso.score_args = {"start": start, "end": end}
            return
    if qso.kind == "repeater":
        qso.score_note = "中继通联不计分"
        qso.score_code = "repeater"
        return

    if qso.kind == "rollcall":
        if not qso.session_id:
            qso.score_note = "点名缺少场次编号，未计分"
            qso.score_code = "rollcall_missing_session"
            qso.blocks_publish = True
            return
        group_id = rules["rollcall_group"]
        group_name = groups[group_id]["name"]
        key = ("rollcall", qso.session_id)
        if key in seen[group_id]:
            qso.score_note = "该场点名已经计过分"
            qso.score_code = "rollcall_duplicate"
            qso.score_group = group_id
            return
        seen[group_id].add(key)
        qso.scored = True
        qso.score_group = group_id
        qso.score_note = f"计入{group_name}"
        qso.score_code = "scored"
        if not rules.get("rollcall_group_confirmed", False):
            qso.score_note += "（点名所属组别尚未最终确认）"
            qso.score_code = "scored_unconfirmed"
        return

    if qso.kind != "qso":
        qso.score_note = "类型无法识别，未计分"
        qso.score_code = "bad_kind"
        qso.blocks_publish = True
        return
    if not qso.band:
        qso.score_note = "无法识别波段或频率，未计分"
        qso.score_code = "missing_band"
        qso.blocks_publish = True
        return
    if qso.band in rules["excluded_bands"]:
        qso.score_note = rules["excluded_bands"][qso.band]
        qso.score_code = "excluded_warc" if "WARC" in qso.score_note else "excluded_unused"
        return
    group_id = band_group(qso.band, rules)
    if not group_id:
        qso.score_note = "该波段本次活动不计分"
        qso.score_code = "unscored_band"
        return
    if not qso.mode:
        qso.score_note = "缺少模式，未计分"
        qso.score_code = "missing_mode"
        qso.blocks_publish = True
        return
    if not qso.campus_raw:
        qso.score_note = "缺少校区编号，未计分"
        qso.score_code = "missing_campus"
        qso.blocks_publish = True
        return
    if not qso.campus:
        qso.score_note = "校区编号无法识别，未计分"
        qso.score_code = "bad_campus"
        qso.blocks_publish = True
        return
    group_name = groups[group_id]["name"]
    key = (qso.band, qso.mode, qso.campus)
    if key in seen[group_id]:
        qso.score_note = "该波段、模式与校区的组合已经计过分"
        qso.score_code = "duplicate_combo"
        qso.score_group = group_id
        return
    seen[group_id].add(key)
    qso.scored = True
    qso.score_group = group_id
    qso.score_note = f"计入{group_name}"
    qso.score_code = "scored"


def score_all(qsos: list[Qso], rules: dict) -> None:
    included = [qso for qso in qsos if qso.include]
    by_hunter: dict[str, list[Qso]] = defaultdict(list)
    for qso in included:
        by_hunter[qso.hunter].append(qso)
    for hunter_qsos in by_hunter.values():
        seen: dict[str, set[tuple]] = {group["id"]: set() for group in rules["groups"]}
        ordered = sorted(hunter_qsos, key=lambda item: (item.date, item.time, item.source_file, item.source_index))
        for qso in ordered:
            classify(qso, rules, seen)


def campus_name(code: str, rules: dict) -> str:
    for campus in rules["campuses"]:
        if campus["code"] == code:
            return campus["name"]
    return code


def award_view(points: int, group: dict) -> dict:
    awards = list(group["awards"])
    top = awards[-1]["points"] if awards else 0
    current = None
    nxt = None
    for award in awards:
        if points >= award["points"]:
            current = award
        elif nxt is None:
            nxt = award
    markers = []
    for award in awards:
        markers.append(
            {
                "id": award["id"],
                "name": award["name"],
                "points": award["points"],
                "percent": 0 if top == 0 else round(100 * award["points"] / top),
                "reached": points >= award["points"],
            }
        )
    return {
        "points": points,
        "award_id": None if current is None else current["id"],
        "award_title": None if current is None else f"{group['name']}{current['name']}",
        "next_title": None if nxt is None else f"{group['name']}{nxt['name']}",
        "remaining": 0 if nxt is None else nxt["points"] - points,
        "percent": 0 if top == 0 else min(100, round(100 * points / top)),
        "markers": markers,
    }


def credit_record(qso: Qso) -> dict:
    if qso.kind == "rollcall":
        return {"kind": "rollcall", "session_id": qso.session_id}
    return {"kind": "qso", "band": qso.band, "mode": qso.mode, "campus": qso.campus}


def hunter_payload(call: str, qsos: list[Qso], rules: dict) -> dict:
    groups_out = []
    for group in rules["groups"]:
        credits = [qso for qso in qsos if qso.scored and qso.score_group == group["id"]]
        credits = sorted(credits, key=lambda item: (item.date, item.time))
        campuses = []
        seen_codes: set[str] = set()
        for qso in credits:
            if qso.campus and qso.campus not in seen_codes:
                seen_codes.add(qso.campus)
                campuses.append({"code": qso.campus, "name": campus_name(qso.campus, rules)})
        view = award_view(len(credits), group)
        view.update(
            {
                "id": group["id"],
                "name": group["name"],
                "description": group["description"],
                "credits": [credit_record(qso) for qso in credits],
                "campuses": campuses,
            }
        )
        groups_out.append(view)

    def place(qso: Qso) -> str:
        if qso.kind == "rollcall":
            return f"点名 {qso.session_id}" if qso.session_id else "点名"
        if qso.campus:
            return f"{campus_name(qso.campus, rules)} {qso.campus}"
        return qso.campus_raw

    visible = sorted(
        [qso for qso in qsos if qso.include],
        key=lambda item: (item.date, item.time, item.source_index),
        reverse=True,
    )
    return {
        "call": call,
        "groups": groups_out,
        "qsos": [
            {
                "date": qso.date,
                "time": qso.time[:5] if qso.time.endswith(":00") else qso.time,
                "activator": qso.activator,
                "band": qso.band,
                "freq_mhz": qso.freq_mhz,
                "mode": qso.mode,
                "rst_sent": qso.rst_sent,
                "rst_rcvd": qso.rst_rcvd,
                "kind": qso.kind,
                "campus": qso.campus,
                "session_id": qso.session_id,
                "place": place(qso),
                "scored": qso.scored,
                "score_group": qso.score_group,
                "score_code": qso.score_code,
                "score_args": qso.score_args,
                "score_note": qso.score_note,
                "comment": qso.comment,
                "source_file": qso.source_file,
            }
            for qso in visible
        ],
    }


def provisional_notes(rules: dict) -> list[str]:
    notes: list[str] = []
    if not rules.get("rollcall_group_confirmed", False):
        group_name = group_by_id(rules)[rules["rollcall_group"]]["name"]
        notes.append(f"点名积分暂计入{group_name}。企划没有写明点名属于哪一组。")
    if rules.get("mode_fold") and not rules.get("mode_fold_confirmed", False):
        folds = [f"{src} 合并为 {dst}" for src, dst in rules["mode_fold"].items() if src != dst]
        if folds:
            notes.append("模式暂按下列方式合并后计分：" + "，".join(folds) + "。")
    notes.extend(rules.get("provisional_notes") or [])
    return notes


def build_meta(rules: dict, included: list[Qso], dataset: str) -> dict:
    hunters = {qso.hunter for qso in included}
    activators = sorted({qso.activator for qso in included if qso.activator})
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    return {
        "event_name": rules["event"]["name"],
        "subtitle": rules["event"]["subtitle"],
        "updated_at": now,
        "timezone_note": rules["event"]["timezone_note"],
        "qso_count": len(included),
        "hunter_count": len(hunters),
        "activators": activators,
        "dataset": dataset,
        "provisional_notes": provisional_notes(rules),
        "contact_callsign": rules["event"]["contact_callsign"],
        "notice_channel": rules["event"]["notice_channel"],
    }


def write_site(qsos: list[Qso], rules: dict, dataset: str) -> dict:
    included = [qso for qso in qsos if qso.include]
    by_call_dir = SITE_DATA / "by-call"
    if by_call_dir.exists():
        shutil.rmtree(by_call_dir)
    by_call_dir.mkdir(parents=True, exist_ok=True)
    grouped: dict[str, list[Qso]] = defaultdict(list)
    for qso in included:
        grouped[qso.hunter].append(qso)
    for call, hunter_qsos in grouped.items():
        payload = hunter_payload(call, hunter_qsos, rules)
        target = by_call_dir / f"{file_id(call)}.json"
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    meta = build_meta(rules, included, dataset)
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    (SITE_DATA / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return meta


def collect_issues(qsos: list[Qso], files: list[dict]) -> dict:
    skipped = [
        {"file": qso.source_file, "index": qso.source_index, "reason": qso.skip_reason, "call": qso.hunter}
        for qso in qsos
        if not qso.include
    ]
    blocking = [
        {
            "file": qso.source_file,
            "index": qso.source_index,
            "call": qso.hunter,
            "reason": qso.skip_reason or qso.score_note,
        }
        for qso in qsos
        if qso.blocks_publish
    ]
    for item in files:
        if item["error"]:
            blocking.append({"file": item["name"], "index": 0, "call": "", "reason": item["error"]})
    warnings = [
        {"file": qso.source_file, "index": qso.source_index, "call": qso.hunter, "reason": warning}
        for qso in qsos
        for warning in qso.warnings
    ]
    return {"skipped": skipped, "blocking": blocking, "warnings": warnings}


def write_report(report: dict) -> None:
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def log_paths(include_examples: bool) -> list[Path]:
    paths = [
        path
        for path in LOG_DIR.iterdir()
        if path.is_file() and path.suffix.lower() in {".csv", ".adi", ".adif"}
    ]
    if include_examples and EXAMPLE_DIR.exists():
        paths.extend(
            path
            for path in EXAMPLE_DIR.iterdir()
            if path.is_file() and path.suffix.lower() in {".csv", ".adi", ".adif"}
        )
    return sorted(paths, key=lambda path: path.name)


ROSTER_CALL_ALIASES = {
    "call": "call",
    "activator": "call",
    "station_callsign": "call",
    "呼号": "call",
    "活动电台": "call",
}
ROSTER_NOTE_ALIASES = {
    "note": "note",
    "comment": "note",
    "备注": "note",
    "说明": "note",
}


def roster_field(name: str | None) -> str:
    if not name:
        return ""
    text = to_halfwidth(name).strip()
    return ROSTER_CALL_ALIASES.get(text.lower()) or ROSTER_CALL_ALIASES.get(text) or ROSTER_NOTE_ALIASES.get(text.lower()) or ROSTER_NOTE_ALIASES.get(text) or ""


def read_roster(path: Path) -> tuple[list[dict], str | None]:
    """读取一份活动电台名册。文件不存在时视为空名单。"""
    if not path.exists():
        return [], None
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return [], f"无法读取活动电台名册：{exc}"
    if not text.strip():
        return [], None
    try:
        rows = list(csv.DictReader(text.splitlines()))
    except csv.Error as exc:
        return [], f"活动电台名册无法解析：{exc}"
    if not rows and "call" not in text.lower() and "呼号" not in text and "活动电台" not in text:
        return [], "活动电台名册缺少呼号列"
    if rows:
        fields = [roster_field(name or "") for name in (rows[0].keys())]
        if "call" not in fields:
            return [], "活动电台名册缺少呼号列"
    stations: list[dict] = []
    for index, row in enumerate(rows, start=2):
        mapped = {roster_field(key or ""): (value or "") for key, value in row.items()}
        call = normalize_call(mapped.get("call", ""))
        note = to_halfwidth(mapped.get("note", "")).strip()
        if not call and not note:
            continue
        stations.append({"line": index, "call": call, "note": note, "file": path.name})
    return stations, None


def accept_roster_rows(rows: list[dict], seen: set[str]) -> tuple[list[dict], list[dict]]:
    accepted: list[dict] = []
    blocking: list[dict] = []
    for row in rows:
        call = row["call"]
        if not call or not CALL_RE.fullmatch(call):
            blocking.append({
                "file": row["file"],
                "index": row["line"],
                "call": call,
                "reason": "活动电台呼号无法识别",
            })
            continue
        if call in seen:
            continue
        seen.add(call)
        accepted.append({"call": call, "note": row["note"]})
    return accepted, blocking


def collect_stations(include_examples: bool) -> tuple[list[dict], list[dict]]:
    paths = [ACTIVATOR_ROSTER]
    if include_examples and ACTIVATOR_EXAMPLE.exists():
        paths.append(ACTIVATOR_EXAMPLE)
    accepted: list[dict] = []
    seen: set[str] = set()
    blocking: list[dict] = []
    for path in paths:
        rows, error = read_roster(path)
        if error:
            blocking.append({"file": path.name, "index": 0, "call": "", "reason": error})
            continue
        got, row_issues = accept_roster_rows(rows, seen)
        accepted.extend(got)
        blocking.extend(row_issues)
    accepted.sort(key=lambda item: item["call"])
    return accepted, blocking


def write_activators(stations: list[dict]) -> None:
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    payload = {"stations": stations}
    (SITE_DATA / "activators.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def print_summary(report: dict) -> None:
    print(
        f"收录 {report['qso_count']} 条通联，{report['hunter_count']} 个呼号；"
        f"活动电台 {report.get('station_count', 0)} 个；"
        f"合并重复 {report['duplicates_merged']} 条；"
        f"跳过 {len(report['skipped'])} 条；"
        f"需处理 {len(report['blocking'])} 条。"
    )
    for item in report["blocking"]:
        where = item["file"] if not item["index"] else f"{item['file']}:{item['index']}"
        print(f"  需处理 {where} {item['call']} {item['reason']}")
    for item in report["warnings"]:
        print(f"  提示 {item['file']}:{item['index']} {item['call']} {item['reason']}")


def build(include_examples: bool, strict: bool) -> int:
    rules = load_rules()
    paths = log_paths(include_examples)
    qsos, files = load_logs(paths, rules)
    qsos, merged = dedup(qsos)
    score_all(qsos, rules)
    dataset = "examples" if include_examples else "official"
    meta = write_site(qsos, rules, dataset)
    stations, station_issues = collect_stations(include_examples)
    write_activators(stations)
    issues = collect_issues(qsos, files)
    issues["blocking"].extend(station_issues)
    report = {
        "dataset": dataset,
        "files": files,
        "duplicates_merged": merged,
        "qso_count": meta["qso_count"],
        "hunter_count": meta["hunter_count"],
        "station_count": len(stations),
        **issues,
    }
    write_report(report)
    print_summary(report)
    if strict and (issues["blocking"] or any(item["error"] for item in files)):
        print("严格模式下发现需处理的记录，已停止发布。")
        return 1
    return 0


def assert_true(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def self_check() -> int:
    assert_true(file_id("bh4abc/p") == "BH4ABC_P", "呼号文件名规范化失败")
    assert_true(normalize_call("ｂｈ４ａｂｃ") == "BH4ABC", "全角呼号应转为半角")
    rules = load_rules()
    csv_path = EXAMPLE_DIR / "score-fixture.csv"
    adif_path = EXAMPLE_DIR / "format-sample.adi"
    csv_rows, csv_error = read_csv(csv_path, rules)
    assert_true(csv_error is None, csv_error or "")
    adif_rows, adif_error = read_adif(adif_path, rules)
    assert_true(adif_error is None, adif_error or "")
    assert_true(len(adif_rows) == 2, "ADIF 示例应有 2 条记录")
    assert_true(adif_rows[0].campus == "ZG" and adif_rows[0].kind == "qso", "ADIF 校区解析失败")
    assert_true(adif_rows[1].kind == "rollcall" and adif_rows[1].session_id == "20270113-1", "ADIF 点名解析失败")

    qsos, _merged = dedup(csv_rows)
    score_all(qsos, rules)
    included = [qso for qso in qsos if qso.include and qso.hunter == "ZJU130T"]
    assert_true(sum(1 for qso in qsos if not qso.include) == 1, "应跳过 1 条缺少呼号的记录")
    assert_true(sum(1 for qso in qsos if qso.blocks_publish) == 2, "缺少呼号和缺少校区应拦截发布")

    def points(call: str, group: str) -> int:
        return sum(1 for qso in qsos if qso.include and qso.hunter == call and qso.scored and qso.score_group == group)

    assert_true(points("ZJU130T", "vhf2m") == 4, f"2米组积分应为 4，实际 {points('ZJU130T', 'vhf2m')}")
    assert_true(points("ZJU130T", "hf") == 3, f"短波组积分应为 3，实际 {points('ZJU130T', 'hf')}")
    assert_true(points("ZJU130U", "hf") == 1, "第二位应答台短波积分应为 1")
    view = award_view(points("ZJU130T", "vhf2m"), group_by_id(rules)["vhf2m"])
    assert_true(view["award_id"] == "silver", "2米组应达到银奖")
    hf_view = award_view(points("ZJU130T", "hf"), group_by_id(rules)["hf"])
    assert_true(hf_view["award_id"] == "bronze" and hf_view["remaining"] == 4, "短波组应达到铜奖且距银奖 4 分")
    none_view = award_view(1, group_by_id(rules)["hf"])
    assert_true(none_view["award_id"] is None and none_view["remaining"] == 2, "1 分距短波铜奖应为 2 分")

    duplicate = next(qso for qso in included if qso.time == "09:05:00")
    assert_true((not duplicate.scored) and "已经计过分" in duplicate.score_note, "重复组合应展示但不重复计分")
    assert_true(any(qso.scored and qso.band == "6m" and qso.score_group == "hf" for qso in included), "6 米应计入短波组")
    assert_true(any(qso.kind == "rollcall" and qso.scored and qso.score_group == "vhf2m" for qso in included), "点名应暂计入 2 米组")
    assert_true(any("WARC" in qso.score_note for qso in included), "WARC 应不计分")
    assert_true(any(qso.kind == "repeater" and not qso.scored for qso in included), "中继应不计分")
    assert_true(any("不在活动时间" in qso.score_note for qso in included), "活动时间外应不计分")

    merged_rows, merged_count = dedup(csv_rows + adif_rows)
    score_all(merged_rows, rules)
    assert_true(merged_count == 2, "ADIF 示例应与 CSV 中的两条记录合并")
    assert_true(
        sum(1 for qso in merged_rows if qso.hunter == "ZJU130T" and qso.scored and qso.score_group == "vhf2m") == 4,
        "合并示例文件后 2 米积分不应变化",
    )

    synthetic = [
        rows_from_mapping(
            {
                "hunter": "ZJU130T",
                "activator": "ZJU130A",
                "qso_date": "2026-12-02",
                "time_on": "100000",
                "band": "2m",
                "mode": "FM",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            1,
            rules,
        ),
        rows_from_mapping(
            {
                "hunter": "ZJU130T",
                "activator": "ZJU130A",
                "qso_date": "2027-03-01",
                "time_on": "100000",
                "band": "2m",
                "mode": "FM",
                "campus": "ZG",
                "kind": "repeater",
            },
            "synthetic",
            2,
            rules,
        ),
        rows_from_mapping(
            {
                "hunter": "ZJU130T",
                "activator": "ZJU130A",
                "qso_date": "2027-03-02",
                "time_on": "100000",
                "band": "2m",
                "mode": "FM",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            3,
            rules,
        ),
    ]
    score_all(synthetic, rules)
    assert_true(synthetic[2].scored and not synthetic[0].scored and not synthetic[1].scored, "时间外记录和中继不应占掉后续有效积分")
    unused = [
        rows_from_mapping(
            {
                "hunter": "ZJU130T",
                "activator": "ZJU130A",
                "qso_date": "2027-03-03",
                "time_on": "100000",
                "band": "60m",
                "mode": "SSB",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            4,
            rules,
        ),
        rows_from_mapping(
            {
                "hunter": "ZJU130T",
                "activator": "ZJU130A",
                "qso_date": "2027-03-03",
                "time_on": "110000",
                "band": "70cm",
                "mode": "FM",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            5,
            rules,
        ),
    ]
    score_all(unused, rules)
    assert_true((not unused[0].scored) and (not unused[0].blocks_publish), "60 米不应计分")
    assert_true((not unused[1].scored) and (not unused[1].blocks_publish), "70 厘米不应计分")
    separate_modes = [
        rows_from_mapping(
            {
                "hunter": "ZJU130M",
                "activator": "ZJU130A",
                "qso_date": "2027-04-01",
                "time_on": "100000",
                "band": "20m",
                "mode": "FM",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            6,
            rules,
        ),
        rows_from_mapping(
            {
                "hunter": "ZJU130M",
                "activator": "ZJU130A",
                "qso_date": "2027-04-01",
                "time_on": "110000",
                "band": "20m",
                "mode": "FT8",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            7,
            rules,
        ),
        rows_from_mapping(
            {
                "hunter": "ZJU130M",
                "activator": "ZJU130A",
                "qso_date": "2027-04-01",
                "time_on": "120000",
                "band": "20m",
                "mode": "USB",
                "campus": "ZG",
                "kind": "qso",
            },
            "synthetic",
            8,
            rules,
        ),
    ]
    score_all(separate_modes, rules)
    assert_true(separate_modes[1].mode == "FT8" and separate_modes[1].scored and separate_modes[1].score_code == "scored", "FT8 应保留为独立模式并计分")
    assert_true(separate_modes[2].mode == "SSB" and separate_modes[2].scored, "USB 应合并为 SSB")
    assert_true(sum(1 for qso in separate_modes if qso.scored) == 3, "FM、FT8、SSB 应各自计 1 分")
    rollcall = next(qso for qso in included if qso.kind == "rollcall" and qso.scored)
    assert_true("尚未最终确认" not in rollcall.score_note, "点名组别已经确认，不应再提示待确认")
    preview, preview_error = read_roster(ACTIVATOR_EXAMPLE)
    assert_true(preview_error is None, preview_error or "示例活动电台名册无法读取")
    assert_true([row["call"] for row in preview] == ["ZJU130A", "ZJU130B"], "示例活动电台名册应有两个呼号")
    listed, listed_issues = collect_stations(True)
    assert_true(not listed_issues, "示例活动电台名册不应拦截发布")
    listed_calls = {item["call"] for item in listed}
    assert_true("ZJU130B" in listed_calls, "活动电台一览应包含名册中的呼号，而不是只看日志")
    _, bad_issues = accept_roster_rows(
        [{"line": 2, "call": "不是呼号", "note": "", "file": "roster.csv"}],
        set(),
    )
    assert_true(len(bad_issues) == 1, "无法识别的活动电台呼号应拦截发布")
    bare_campus = rows_from_mapping(
        {
            "hunter": "B0TEST",
            "activator": "BG5CVB",
            "qso_date": "2027-02-01",
            "time_on": "083054",
            "band": "20m",
            "mode": "CW",
            "comment": "ZJ",
            "kind": "qso",
        },
        "comment-campus",
        1,
        rules,
    )
    assert_true(bare_campus.campus == "ZJ", "备注里只写校区缩写时应识别为校区")
    score_all([bare_campus], rules)
    assert_true(bare_campus.scored and bare_campus.score_group == "hf", "活动时间内只写校区缩写的通联应计入短波组")
    print("自检通过。")
    return 0


def main() -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(description="根据通联日志生成 ZJU130 查询数据")
    parser.add_argument("--examples", action="store_true", help="连同 logs/examples 一起构建，仅用于预览")
    parser.add_argument("--strict", action="store_true", help="存在缺字段或无法识别的记录时返回失败，用于正式发布")
    parser.add_argument("--self-check", action="store_true", help="用示例日志核对计分规则")
    args = parser.parse_args()
    if args.self_check:
        return self_check()
    return build(include_examples=args.examples, strict=args.strict)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"自检失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
