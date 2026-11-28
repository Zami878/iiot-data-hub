"""Start the simulator: tick loop, MQTT/Modbus/OPC UA outputs and the control API."""

import uvicorn

from iiot_common.log import configure_logging
from simulator.app import create_app
from simulator.config import Settings


def main() -> None:
    settings = Settings()  # values come from the environment (SIM_*)
    configure_logging("simulator", settings.log_level)
    uvicorn.run(
        create_app(settings), host=settings.listen_host, port=settings.http_port, log_config=None
    )
