"""Run the simulator: step every motor once per interval and publish over MQTT.

MQTT QoS (quality of service) 1 = "at least once": the broker acknowledges each message and
the client resends if no acknowledgement arrives. Duplicates are possible, which is harmless
here because the database overwrites a point with the same device, metric and timestamp.
"""

import asyncio
import logging
import random
import signal
from datetime import UTC, datetime

import aiomqtt

from iiot_common.log import configure_logging
from simulator.config import Settings
from simulator.model import build_fleet
from simulator.payload import build_payload, topic_for

log = logging.getLogger("simulator")

MAX_BACKOFF_S = 30.0


async def publish_forever(settings: Settings, stop: asyncio.Event) -> None:
    fleet = build_fleet(settings.motors, settings.seed)
    attempt = 0
    while not stop.is_set():
        try:
            async with aiomqtt.Client(
                hostname=settings.mqtt_host,
                port=settings.mqtt_port,
                username=settings.mqtt_username,
                password=settings.mqtt_password.get_secret_value(),
                identifier="simulator",
            ) as client:
                log.info("connected to broker", extra={"host": settings.mqtt_host})
                attempt = 0
                while not stop.is_set():
                    ts = datetime.now(UTC)
                    for device_id, motor in fleet.items():
                        telemetry = motor.step(settings.interval_s)
                        await client.publish(
                            topic_for(device_id), build_payload(device_id, ts, telemetry), qos=1
                        )
                    try:
                        await asyncio.wait_for(stop.wait(), timeout=settings.interval_s)
                    except TimeoutError:
                        pass
        except aiomqtt.MqttError as exc:
            # Exponential backoff with jitter: wait 1, 2, 4 ... 30 s plus a random extra,
            # so many clients don't all reconnect at the same instant after a broker restart.
            delay = min(2**attempt, MAX_BACKOFF_S) + random.uniform(0, 1)  # noqa: S311
            attempt += 1
            log.warning("broker unavailable, retrying", extra={"error": str(exc), "delay_s": delay})
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except TimeoutError:
                pass
    log.info("stopped")


async def run() -> None:
    settings = Settings()  # values come from the environment (SIM_*)
    configure_logging("simulator", settings.log_level)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):  # graceful shutdown on Ctrl+C or docker stop
        loop.add_signal_handler(sig, stop.set)
    log.info("starting", extra={"motors": settings.motors, "interval_s": settings.interval_s})
    await publish_forever(settings, stop)


def main() -> None:
    asyncio.run(run())
