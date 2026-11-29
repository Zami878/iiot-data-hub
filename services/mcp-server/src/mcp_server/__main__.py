import uvicorn

from iiot_common.log import configure_logging
from mcp_server.config import Settings
from mcp_server.server import create_app

LISTEN_HOST = "0.0.0.0"  # noqa: S104 - inside a container; not published to the host


def main() -> None:
    settings = Settings()  # values come from the environment (MCP_*)
    configure_logging("mcp-server", settings.log_level)
    app = create_app(
        settings.api_url,
        settings.ml_url,
        settings.token.get_secret_value(),
        settings.cmms_url,
        settings.cmms_token.get_secret_value(),
        settings.api_token.get_secret_value() if settings.api_token else None,
    )
    uvicorn.run(app, host=LISTEN_HOST, port=settings.http_port, log_config=None)
