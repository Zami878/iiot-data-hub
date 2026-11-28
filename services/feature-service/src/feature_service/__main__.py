import uvicorn

from feature_service.app import create_app
from feature_service.config import Settings
from iiot_common.log import configure_logging

LISTEN_HOST = "0.0.0.0"  # noqa: S104 - inside a container; Compose decides exposure


def main() -> None:
    settings = Settings()  # values come from the environment (FS_*)
    configure_logging("feature-service", settings.log_level)
    uvicorn.run(create_app(settings), host=LISTEN_HOST, port=settings.http_port, log_config=None)
