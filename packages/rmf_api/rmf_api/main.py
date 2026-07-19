"""uvicorn 入口。"""

from __future__ import annotations

from rmf_api.app import create_app
from rmf_api.settings import Settings

app = create_app()


def run() -> None:
    """命令行启动 HTTP 服务。"""
    import uvicorn

    settings = Settings()
    uvicorn.run(
        "rmf_api.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    run()
