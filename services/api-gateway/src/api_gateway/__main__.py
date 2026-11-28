import uvicorn

from api_gateway.app import create_app
from api_gateway.config import Settings
from iiot_common.log import configure_logging

# Listen on all interfaces inside the container; Compose decides what is exposed (localhost only).
LISTEN_HOST = "0.0.0.0"  # noqa: S104


def main() -> None:
    settings = Settings()  # values come from the environment (API_*)
    configure_logging("api-gateway", settings.log_level)
    uvicorn.run(create_app(settings), host=LISTEN_HOST, port=settings.http_port, log_config=None)
