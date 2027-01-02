import os
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from darkboard.benchmark import BenchmarkError
from darkboard.web import create_app


def main() -> None:
    host = "127.0.0.1"
    port = int(os.environ.get("DARKBOARD_PORT", "8765"))
    catalog = os.environ.get("DARKBOARD_BENCHMARK_CATALOG")
    try:
        app = create_app(
            data_dir=os.environ.get("DARKBOARD_DATA_DIR", "var"),
            benchmark_catalog=Path(catalog) if catalog else None,
        )
    except BenchmarkError as error:
        source = f"DARKBOARD_BENCHMARK_CATALOG={catalog}" if catalog else "内置基准目录"
        print(f"无法加载{source}：{error}", file=sys.stderr)
        raise SystemExit(1) from None
    if os.environ.get("DARKBOARD_NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
