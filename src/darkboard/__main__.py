import os
import threading
import webbrowser

import uvicorn

from darkboard.web import create_app


def main() -> None:
    host = "127.0.0.1"
    port = int(os.environ.get("DARKBOARD_PORT", "8765"))
    app = create_app(data_dir=os.environ.get("DARKBOARD_DATA_DIR", "var"))
    if os.environ.get("DARKBOARD_NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{host}:{port}")).start()
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
