import uvicorn

from cmms.app import create_app
from cmms.config import Settings
from iiot_common.log import configure_logging

LISTEN_HOST = "0.0.0.0"  # noqa: S104 - inside a container; not published to the host


def main() -> None:
    settings = Settings()  # values come from the environment (CMMS_*)
    configure_logging("cmms", settings.log_level)
    uvicorn.run(create_app(settings), host=LISTEN_HOST, port=settings.http_port, log_config=None)
