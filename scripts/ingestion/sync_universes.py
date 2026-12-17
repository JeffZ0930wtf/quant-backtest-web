"""python -m scripts.ingestion.sync_universes — bootstrap or update the historical catalog."""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.data.maintenance_adapters import _RateGate, _query
from app.data.providers.tushare_provider import TushareProvider
from app.data.reference_sync import sync_references


def main():
    settings = get_settings()
    provider = TushareProvider(settings.tushare.token)
    gate = _RateGate(3)
    today = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d")
    root = Path(settings.project_root) / settings.paths.data_dir
    count = sync_references(root, lambda api, **kw: _query(provider, api, gate=gate, **kw), today)
    print(f"{today} 已发布 {count} 份标的池与指数估值数据")


if __name__ == "__main__":
    main()
