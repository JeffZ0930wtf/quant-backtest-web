"""构建标的中文名称 + 拼音表：``data/asset_names.json``。

数据来源
--------
1. 股票名称：tushare ``stock_basic``（需要 token，顺序同其他脚本）。
2. ETF / 指数名称：本文件里的 ``CURATED``（我们实际会回测的那批）。
3. 拼音：``mozillazg/pinyin-data`` 的 ``pinyin.txt``（缓存到 ``data/_pinyin.txt``），
   只取每个字的第一个读音，再去掉声调；多音字用 ``OVERRIDES`` 修正。

产出结构
--------
::

    {"generated_at": "...",
     "assets": {"000001.SZ": {"name": "平安银行", "type": "stock",
                              "pinyin": "pinganyinhang", "initials": "payh"}}}
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import unicodedata
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from _project_paths import project_root_for_script  # noqa: E402

PROJECT_ROOT = project_root_for_script(__file__)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.assets.catalog_service import upsert_asset_metadata  # noqa: E402

DATA_DIR = PROJECT_ROOT / "data"

def _amv_bt_root() -> Path:
    """amv_bt 目录：仓库内的 ``amv_bt/`` 优先，其次同级 ``../amv_bt``。"""

    nested = PROJECT_ROOT / "amv_bt"
    if nested.is_dir():
        return nested
    return PROJECT_ROOT.parent / "amv_bt"

PINYIN_CACHE = DATA_DIR / "_pinyin.txt"
PINYIN_URL = "https://raw.githubusercontent.com/mozillazg/pinyin-data/master/pinyin.txt"
TOKEN_FILE = _amv_bt_root() / ".ts_token"

# 我们真正会用到、且 tushare stock_basic 里没有的标的
CURATED: dict[str, tuple[str, str]] = {
    "510300.SH": ("沪深300ETF", "etf"),
    "510500.SH": ("中证500ETF", "etf"),
    "512100.SH": ("中证1000ETF", "etf"),
    "512890.SH": ("红利低波ETF", "etf"),
    "563300.SH": ("中证2000ETF", "etf"),
    "000300.SH": ("沪深300", "index"),
    "000852.SH": ("中证1000", "index"),
    "000905.SH": ("中证500", "index"),
    "932000.CSI": ("中证2000", "index"),
    "000001.SH": ("上证指数", "index"),
    "399001.SZ": ("深证成指", "index"),
    "399006.SZ": ("创业板指", "index"),
}

# 名字里高频出现、靠「第一读音」会读错的多音字（值是无声调全拼，首字母由它推导）
OVERRIDES: dict[str, str] = {
    "行": "hang",  # 银行 / 杭州银行
    "重": "zhong",  # 重工 / 重汽
    "长": "chang",  # 长江 / 长虹 / 长春
    "藏": "zang",  # 西藏
    "都": "du",  # 成都
    "厦": "xia",  # 厦门
    "蚌": "beng",  # 蚌埠
    "会": "kuai",  # 会展？名字里少见，留作兜底
    "传": "chuan",  # 传媒
}


def strip_tone(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    out = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return out.replace("ü", "v").replace("Ü", "V").lower()


def load_pinyin_table(path: Path = PINYIN_CACHE) -> dict[str, str]:
    """U+4E00 之类的码位 → 不带声调的拼音（取第一个读音）。"""
    table: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("U+"):
            continue
        head, _, rest = line.partition(":")
        try:
            ch = chr(int(head[2:].strip(), 16))
        except ValueError:
            continue
        reading = rest.split("#", 1)[0].split(",")[0].strip()
        if reading:
            table[ch] = strip_tone(reading)
    return table


def ensure_pinyin_file(refresh: bool = False) -> Path:
    if PINYIN_CACHE.exists() and not refresh:
        return PINYIN_CACHE
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(PINYIN_URL, timeout=60) as resp:  # noqa: S310 - 固定 https 地址
        payload = resp.read()
    PINYIN_CACHE.write_bytes(payload)
    return PINYIN_CACHE


def to_pinyin(name: str, table: dict[str, str]) -> tuple[str, str]:
    """返回 (全拼, 首字母)。非汉字字符按原样保留到全拼里。"""
    full: list[str] = []
    initials: list[str] = []
    for ch in name:
        if ch in OVERRIDES:
            syllable = OVERRIDES[ch]
            full.append(syllable)
            initials.append(syllable[0])
            continue
        if ch in table:
            syllable = table[ch]
            full.append(syllable)
            initials.append(syllable[0])
            continue
        if ch.isascii() and ch.isalnum():
            full.append(ch.lower())
            initials.append(ch.lower())
        # 其它（*、空格、括号）忽略
    return "".join(full), "".join(initials)


def read_token() -> str:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if token:
        return token
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    return ""


def fetch_stock_basic(token: str) -> list[tuple[str, str]]:
    import urllib.error

    body = json.dumps(
        {
            "api_name": "stock_basic",
            "token": token,
            "params": {"list_status": "L"},
            "fields": "ts_code,name",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        "http://api.tushare.pro", data=body, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:  # noqa: S310 - 固定 http 地址
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError) as exc:  # pragma: no cover - 网络问题
        raise SystemExit(f"tushare stock_basic 拉取失败：{exc}") from exc
    if payload.get("code") != 0:
        raise SystemExit(f"tushare 返回错误：{payload.get('msg')}")
    data = payload["data"]
    index = {name: i for i, name in enumerate(data["fields"])}
    return [(row[index["ts_code"]], row[index["name"]]) for row in data["items"]]


def collect_local_codes() -> dict[str, str]:
    """本地已有行情、但两个来源都没覆盖到的代码。"""
    found: dict[str, str] = {}
    for asset_type in ("stock", "etf", "index"):
        root = DATA_DIR / asset_type / "daily"
        if not root.exists():
            continue
        for child in root.iterdir():
            if child.is_dir() and child.name.startswith("code="):
                code = child.name.split("=", 1)[1]
                found.setdefault(code, asset_type)
    return found


def build(refresh_pinyin: bool = False) -> dict[str, object]:
    pinyin_path = ensure_pinyin_file(refresh=refresh_pinyin)
    table = load_pinyin_table(pinyin_path)

    names: dict[str, tuple[str, str]] = {}
    for code, (name, asset_type) in CURATED.items():
        names[code] = (name, asset_type)

    token = read_token()
    stocks: list[tuple[str, str]] = []
    if token:
        stocks = fetch_stock_basic(token)
        for code, name in stocks:
            names.setdefault(code, (name, "stock"))
    for code, asset_type in collect_local_codes().items():
        names.setdefault(code, (code, asset_type))

    assets: dict[str, dict[str, str]] = {}
    for code, (name, asset_type) in sorted(names.items()):
        pinyin, initials = to_pinyin(name, table)
        assets[code] = {
            "name": name,
            "type": asset_type,
            "pinyin": pinyin,
            "initials": initials,
        }

    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "sources": {
            "stock_basic": len(stocks),
            "curated": len(CURATED),
            "pinyin": str(pinyin_path.name),
        },
        "assets": assets,
    }
    upsert_asset_metadata(
        DATA_DIR,
        [{"code": code, **metadata} for code, metadata in assets.items()],
        replace=True,
        sources=payload["sources"],
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="构建标的中文名称与拼音表")
    parser.add_argument("--refresh-pinyin", action="store_true", help="重新下载拼音表")
    args = parser.parse_args()

    payload = build(refresh_pinyin=args.refresh_pinyin)
    assets = payload["assets"]
    out = DATA_DIR / "asset_names.json"
    print(f"written {out} · {len(assets)} assets · {out.stat().st_size / 1024:.0f} KB")
    for probe in ("512100.SH", "000852.SH", "000001.SZ", "600519.SH", "300750.SZ"):
        if probe in assets:
            meta = assets[probe]
            print(f"  {probe}: {meta['name']} · {meta['pinyin']} · {meta['initials']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
