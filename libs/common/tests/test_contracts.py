"""The committed JSON Schema must match the code. If this fails, run `make contracts`."""

from pathlib import Path

from iiot_common.contracts import CONTRACTS, render

CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"


def test_committed_contracts_are_up_to_date() -> None:
    for filename, model in CONTRACTS.items():
        committed = (CONTRACTS_DIR / filename).read_text()
        assert committed == render(model), f"{filename} is stale: run `make contracts`"
