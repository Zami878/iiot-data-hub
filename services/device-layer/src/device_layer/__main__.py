import uvicorn

from device_layer.app import create_app
from device_layer.config import Settings
from iiot_common.log import configure_logging

# Inside a container the service must listen on all interfaces to be reachable; which ports
# are exposed outside the container is decided by Compose, not here.
LISTEN_HOST = "0.0.0.0"  # noqa: S104


def main() -> None:
    settings = Settings()  # values come from the environment (DL_*)
    configure_logging("device-layer", settings.log_level)
    uvicorn.run(create_app(settings), host=LISTEN_HOST, port=settings.http_port, log_config=None)
