"""The one interface every protocol adapter implements.

An adapter knows how to talk to devices over one protocol and yields canonical `Reading`s.
The rest of the Device Layer never knows which protocol a reading came from, so Modbus and
OPC UA (M1) plug in without changing the writer, the database or anything downstream.
"""

from collections.abc import AsyncIterator
from typing import Protocol

from iiot_common.reading import Reading


class Adapter(Protocol):
    name: str

    @property
    def connected(self) -> bool: ...

    def readings(self) -> AsyncIterator[list[Reading]]:
        """Yield batches of readings forever, reconnecting on its own after failures."""
        ...
