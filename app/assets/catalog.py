"""标的目录：中文名称 / 拼音 / 首字母 / 本地是否有数据。

数据文件 ``data/asset_names.json`` 由 ``scripts/ingestion/build_asset_names.py`` 生成。
运行时只读这份 JSON，并在查询时探测本机是否真的下过这个标的的行情。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.core.config import PROJECT_ROOT, get_settings

CODE_RE = re.compile(r"^\d{6}\.(SH|SZ|BJ|CSI)$", re.IGNORECASE)


@dataclass(frozen=True)
class AssetMeta:
    code: str
    name: str
    asset_type: str
    pinyin: str
    initials: str

    @property
    def label(self) -> str:
        if self.name and self.name != self.code:
            return f"{self.name}（{self.code}）"
        return self.code

    @property
    def ref(self) -> str:
        return f"{self.asset_type}:{self.code}"

    def to_dict(self, *, available: bool) -> dict[str, object]:
        return {
            "code": self.code,
            "name": self.name,
            "asset_type": self.asset_type,
            "pinyin": self.pinyin,
            "initials": self.initials,
            "label": self.label,
            "ref": self.ref,
            "available": available,
        }


def _catalog_path(data_dir: Path | None = None) -> Path:
    root = Path(data_dir) if data_dir is not None else Path(get_settings().paths.data_dir)
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    return root / "asset_names.json"


def load_catalog(data_dir: Path | None = None) -> dict[str, AssetMeta]:
    path = _catalog_path(data_dir)
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    assets = payload.get("assets", {})
    out: dict[str, AssetMeta] = {}
    for code, meta in assets.items():
        normalized_code = normalize_code(str(code))
        out[normalized_code] = AssetMeta(
            code=normalized_code,
            name=str(meta.get("name", code)),
            asset_type=str(meta.get("type", "stock")),
            pinyin=str(meta.get("pinyin", "")),
            initials=str(meta.get("initials", "")),
        )
    return out


_cache: dict[str, object] = {"path": None, "mtime": None, "catalog": {}}


def invalidate_catalog_cache(data_dir: Path | None = None) -> None:
    """Clear the cached catalog after a successful metadata write."""
    path = _catalog_path(data_dir) if data_dir is not None else None
    if path is None or _cache["path"] == str(path):
        _cache.update({"path": None, "mtime": None, "catalog": {}})


def catalog() -> dict[str, AssetMeta]:
    """按文件 mtime 缓存的目录；重建 JSON 后无需重启。"""
    path = _catalog_path()
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return {}
    if _cache["path"] == str(path) and _cache["mtime"] == mtime:
        return _cache["catalog"]  # type: ignore[return-value]
    data = load_catalog()
    _cache.update({"path": str(path), "mtime": mtime, "catalog": data})
    return data


def meta_for(code: str) -> AssetMeta | None:
    return catalog().get(normalize_code(code))


def normalize_code(raw: str) -> str:
    """接受 ``512100`` / ``sh.512100`` / ``512100.SH`` / ``etf:512100.SH``。"""
    text = raw.strip()
    if ":" in text:
        text = text.split(":", 1)[1].strip()
    text = re.sub(r"^(sh|sz)\.", "", text, flags=re.IGNORECASE).upper()
    if CODE_RE.match(text):
        return text
    if text.isdigit() and len(text) == 6:
        # 6 位纯数字：6/9 开头是沪市，其余当深市；ETF 也遵循这条近似规则
        return f"{text}.SH" if text[0] in "569" else f"{text}.SZ"
    return text.upper()


def _data_root(data_dir: Path | None = None) -> Path:
    root = Path(data_dir) if data_dir is not None else Path(get_settings().paths.data_dir)
    if not root.is_absolute():
        root = PROJECT_ROOT / root
    return root


def _available_codes(data_dir: Path | None = None) -> set[str]:
    """一次列目录拿到「本地有行情」的代码集合。

    逐个 ``code=XXXX`` 目录做 ``exists()`` 在 5000+ 标的的目录上会明显拖慢联想，这里只扫
    三个 daily 目录（实际只有十来个子目录）。
    """
    root = _data_root(data_dir)
    codes: set[str] = set()
    for asset_type in ("stock", "etf", "index"):
        base = root / asset_type / "daily"
        if not base.exists():
            continue
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.startswith("code="):
                codes.add(name[5:].upper())
    return codes


def is_available(
    code: str,
    asset_type: str | None = None,
    data_dir: Path | None = None,
    codes: set[str] | None = None,
) -> bool:
    target = normalize_code(code)
    if codes is not None:
        return target in codes
    return target in _available_codes(data_dir)


def label_for(code: str) -> str:
    meta = meta_for(code)
    return meta.label if meta else code


def resolve(codes: Iterable[str]) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for raw in codes:
        code = normalize_code(raw)
        if not code:
            continue
        meta = catalog().get(code)
        if meta is None:
            out[code] = {
                "code": code,
                "name": code,
                "asset_type": "unknown",
                "label": code,
                "available": is_available(code),
            }
            continue
        out[code] = meta.to_dict(available=is_available(code, meta.asset_type))
    return out


def _score(meta: AssetMeta, query: str) -> int | None:
    """越小越靠前；None 表示不匹配。"""
    q = query.lower()
    code = meta.code.lower()
    bare = code.split(".", 1)[0]
    if q == code or q == bare:
        return 0
    if code.startswith(q) or bare.startswith(q):
        return 1
    if meta.initials and meta.initials == q:
        return 2
    if meta.initials and meta.initials.startswith(q):
        return 3
    if meta.name.lower().startswith(q):
        return 4
    if q in meta.name.lower():
        return 5
    if meta.pinyin and meta.pinyin.startswith(q):
        return 6
    if q in meta.pinyin:
        return 7
    return None


def search(query: str, *, limit: int = 12, data_dir: Path | None = None) -> list[dict[str, object]]:
    text = query.strip()
    if not text:
        return []
    ranked: list[tuple[int, str, AssetMeta]] = []
    for meta in catalog().values():
        score = _score(meta, text)
        if score is not None:
            ranked.append((score, meta.code, meta))
    if not ranked:
        return []
    # 先按「匹配度 + 代码」排出候选，只对候选查一次本地数据，避免全表碰文件系统
    ranked.sort(key=lambda item: (item[0], item[1]))
    head = ranked[: max(limit * 4, 40)]
    codes = _available_codes(data_dir)
    head.sort(key=lambda item: (item[0], 0 if item[2].code in codes else 1, item[1]))
    return [meta.to_dict(available=meta.code in codes) for _, _, meta in head[:limit]]


def all_assets(*, data_dir: Path | None = None) -> list[dict[str, object]]:
    codes = _available_codes(data_dir)
    return [
        meta.to_dict(available=meta.code in codes)
        for meta in sorted(catalog().values(), key=lambda m: m.code)
    ]


def ensure_catalog_file() -> bool:
    """给测试用：确认目录文件存在。"""
    return _catalog_path().exists()
