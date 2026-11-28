import uvicorn

from agent.app import create_app
from agent.config import Settings
from iiot_common.log import configure_logging

LISTEN_HOST = "0.0.0.0"  # noqa: S104 - inside a container; reached through the API gateway


def main() -> None:
    settings = Settings()  # values come from the environment (AGENT_*, ANTHROPIC_API_KEY)
    configure_logging("agent", settings.log_level)
    uvicorn.run(create_app(settings), host=LISTEN_HOST, port=settings.http_port, log_config=None)
