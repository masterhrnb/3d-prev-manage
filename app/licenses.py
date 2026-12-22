"""ライセンスの一覧と、同梱ファイルからの読み取り。

ここでの「商用」「作者名の表示」は、各ライセンスの一般的な条件を短くしたもの。
最終的な条件は、必ず配布ページの記載で確かめる。
"""
import json
import re
import struct

# commercial: 使える=True / 使えない=False / 要確認=None
# credit:     必要=True / 不要=False / 要確認=None
LICENSES = [
    {"id": "", "label": "未確認", "commercial": None, "credit": None},
    {"id": "cc0", "label": "CC0(権利放棄)", "commercial": True, "credit": False},
    {"id": "cc-by", "label": "CC BY(表示)", "commercial": True, "credit": True},
    {"id": "cc-by-sa", "label": "CC BY-SA(表示・継承)", "commercial": True, "credit": True},
    {"id": "cc-by-nd", "label": "CC BY-ND(表示・改変禁止)", "commercial": True, "credit": True},
    {"id": "cc-by-nc", "label": "CC BY-NC(表示・非営利)", "commercial": False, "credit": True},
    {"id": "cc-by-nc-sa", "label": "CC BY-NC-SA(表示・非営利・継承)", "commercial": False, "credit": True},
    {"id": "cc-by-nc-nd", "label": "CC BY-NC-ND(表示・非営利・改変禁止)", "commercial": False, "credit": True},
    {"id": "mit", "label": "MIT", "commercial": True, "credit": True},
    {"id": "custom", "label": "配布サイト独自の条件", "commercial": None, "credit": None},
]
IDS = {x["id"] for x in LICENSES}

_CC_URL = re.compile(r"creativecommons\.org/(licenses/(by(?:-nc)?(?:-sa|-nd)?)/([\d.]+)|publicdomain/zero/([\d.]+))", re.I)
_CC_CODE = re.compile(r"\bCC[\s\-_]?BY((?:[\s\-_](?:NC|SA|ND))*)(?:[\s\-_]?v?(\d\.\d))?(?![A-Za-z])", re.I)
_CC_WORDS = re.compile(
    r"(?:creative commons|\bCC\b)[\s:\-–]*attribution((?:[\s\-–,]*(?:non[\s\-]?commercial|share[\s\-]?alike|no[\s\-]?deriv(?:ative)?s?))*)"
    r"(?:\s*(?:v|version)?\s*(\d\.\d))?", re.I)
_CC0 = re.compile(r"\bCC[\s\-]?0\b|creative commons zero|public domain dedication", re.I)
_MIT = re.compile(r"\bMIT License\b|Permission is hereby granted, free of charge", re.I)


def detect(text):
    """文章からライセンスを探す。(id, 表記) を返し、分からなければ ("", "")。

    複数の種類が書かれていて決められないときも、当て推量をせず空で返す。
    """
    if not text:
        return "", ""
    text = text[:200000]
    found = {}
    for m in _CC_URL.finditer(text):
        if m.group(2):
            code = "cc-" + m.group(2).lower()
            found.setdefault(code, "CC " + m.group(2).upper() + " " + m.group(3).strip("."))
        else:
            found.setdefault("cc0", "CC0 " + m.group(4).strip("."))
    if not found:
        for m in _CC_CODE.finditer(text):
            parts = [p.lower() for p in re.split(r"[\s\-_]+", m.group(1)) if p]
            code = _normalize(parts)
            found.setdefault(code, _label(code, m.group(2)))
        for m in _CC_WORDS.finditer(text):
            words = m.group(1).lower()
            parts = []
            if "commercial" in words:
                parts.append("nc")
            if "share" in words:
                parts.append("sa")
            if "deriv" in words:
                parts.append("nd")
            code = _normalize(parts)
            found.setdefault(code, _label(code, m.group(2)))
        if _CC0.search(text):
            found.setdefault("cc0", "CC0")
        if not found and _MIT.search(text):
            found["mit"] = "MIT"
    if len(found) == 1:
        return next(iter(found.items()))
    return "", ""


def _normalize(parts):
    code = "cc-by"
    for key in ("nc", "sa", "nd"):
        if key in parts:
            code += "-" + key
    return code if code in IDS else "cc-by"


def _label(code, version):
    return "CC " + code[3:].upper() + ((" " + version) if version else "")


_FIELD = re.compile(r"^[\s*\-]*(title|source|author|creator|artist|license type|license|licence)\s*[:：]\s*(.+?)\s*$", re.I | re.M)
_URL = re.compile(r"https?://[^\s<>\"')\]]+")


def read_info_text(text):
    """license.txt などの「項目: 値」を拾う。"""
    out = {}
    for key, value in _FIELD.findall(text[:200000]):
        key = key.lower()
        if key in ("creator", "artist"):
            key = "author"
        if key.startswith("licen"):
            continue
        if key == "source":
            m = _URL.search(value)
            if not m:
                continue
            value = m.group(0)
        if key == "author":
            value = re.sub(r"\s*\(https?://[^)]*\)\s*$", "", value)
        out.setdefault(key, value[:300])
    lid, detail = detect(text)
    if lid:
        out["license"] = lid
        out["license_detail"] = detail
    return out


def gltf_json(path):
    """GLB / glTF の先頭にある情報(JSON)だけを読む。読めなければ None。"""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:4] == b"glTF":
                length, kind = struct.unpack("<I4s", f.read(8))
                if kind != b"JSON" or length > 256 * 1024 * 1024:
                    return None
                return json.loads(f.read(length).decode("utf-8", "replace"))
            f.seek(0, 2)
            if f.tell() > 256 * 1024 * 1024:
                return None
            f.seek(0)
            return json.loads(f.read().decode("utf-8-sig", "replace"))
    except (OSError, ValueError, struct.error):
        return None


def read_gltf_info(doc):
    out = {}
    asset = doc.get("asset") if isinstance(doc, dict) else None
    if not isinstance(asset, dict):
        return out
    extras = asset.get("extras") if isinstance(asset.get("extras"), dict) else {}
    for key in ("title", "author", "source"):
        value = extras.get(key)
        if isinstance(value, str) and value.strip():
            value = value.strip()
            if key == "source" and not value.startswith(("http://", "https://")):
                continue
            if key == "author":
                value = re.sub(r"\s*\(https?://[^)]*\)\s*$", "", value)
            out[key] = value[:300]
    texts = [str(extras.get("license") or ""), str(asset.get("copyright") or "")]
    for t in texts:
        lid, detail = detect(t)
        if lid:
            out["license"], out["license_detail"] = lid, detail
            break
    return out
