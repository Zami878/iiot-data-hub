#!/usr/bin/env bash
# Download Amazon's VisA dataset (1.9 GB, CC BY 4.0) and keep only the circuit boards (ADR-018).
# The archive is checked against a pinned SHA-256 hash before anything is extracted.
# Usage: scripts/fetch_visa.sh [target dir, default data/visa]
set -euo pipefail

URL="https://amazon-visual-anomaly.s3.us-west-2.amazonaws.com/VisA_20220922.tar"
SHA256="2eb8690c803ab37de0324772964100169ec8ba1fa3f7e94291c9ca673f40f362"
DEST="${1:-data/visa}"
TAR="${DEST}/VisA_20220922.tar"

if [[ -f "${DEST}/split_csv/1cls.csv" && -d "${DEST}/pcb4" ]]; then
  echo "VisA already in ${DEST}"; exit 0
fi
mkdir -p "${DEST}"
if [[ ! -f "${TAR}" ]]; then
  # The server limits each connection to ~0.5 MB/s, so parallel ranges help a lot.
  if command -v aria2c >/dev/null; then
    aria2c -x16 -s16 -k5M --file-allocation=none -d "${DEST}" -o "$(basename "${TAR}")" "${URL}"
  else
    echo "tip: install aria2 for a ~10x faster download"; curl -fL -o "${TAR}" "${URL}"
  fi
fi
echo "${SHA256}  ${TAR}" | sha256sum -c -
# Only these members; tar refuses absolute paths and '..' by default.
tar -xf "${TAR}" -C "${DEST}" pcb1 pcb2 pcb3 pcb4 split_csv LICENSE-DATASET
rm -f "${TAR}"
echo "VisA circuit boards ready in ${DEST}"
