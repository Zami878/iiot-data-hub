"""Export the Pydantic models as JSON Schema files in /contracts.

JSON Schema is language-neutral, so a future service in another language (or the
frontend) can validate the same messages. A test fails if the committed file is out of
date, so the contract and the code can't drift apart.

Regenerate with: `make contracts`
"""

import json
import sys
from pathlib import Path
from typing import Any

from iiot_common.reading import Reading

CONTRACTS: dict[str, type[Reading]] = {"reading.v1.schema.json": Reading}


def render(model: type[Reading]) -> str:
    schema: dict[str, Any] = model.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("contracts")
    out_dir.mkdir(parents=True, exist_ok=True)
    for filename, model in CONTRACTS.items():
        (out_dir / filename).write_text(render(model))
        print(f"wrote {out_dir / filename}")


if __name__ == "__main__":
    main()
