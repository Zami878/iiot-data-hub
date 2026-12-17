# Runbooks: what to do when something goes wrong

Each entry: what you see, why it happens, what to do. Commands assume the repo root.

## The dashboard says "Sign in" and the password is rejected
- Passwords for `operator`, `maintenance` and `admin` are in `.env` (`*_PASSWORD`).
- After 5 wrong attempts, sign-in is blocked for 5 minutes for that user and address (by design).
- Lost `.env`? Delete `secrets/users.json` and the three password lines in `.env`, run `make env`, then `make up`.

## The dashboard shows values as "stale" or a motor as "No data"
- **Why:** no fresh reading for 10 s or more.
- **Check:** `make ps` (is `simulator` healthy?), then `curl -s 127.0.0.1:8001/readyz` (is the Device
  Layer connected to MQTT, Modbus and OPC UA?).
- **Expected recovery:** adapters reconnect with backoff by themselves (measured: 18 s after the
  simulator came back). Restart only if `readyz` stays at 503: `docker compose -f deploy/compose/compose.yaml --env-file .env restart device-layer`.

## No predictions ("Waiting for model")
- The first prediction needs about 30 s of data per motor.
- **Check:** `curl -s 127.0.0.1:8003/stats` (feature vectors) and `curl -s 127.0.0.1:8004/stats` (predictions).
- If features flow but there are no predictions, check `make logs` for ml-service errors (for example
  a model checksum mismatch: restore `ml/models/v1` from Git, or retrain with `make train`).

## InfluxDB keeps restarting ("failed to parse catalog log" or "another process has written to the WAL")
- **Why:** the machine shut down or ran out of disk while InfluxDB was writing. It left files of
  0 bytes in its data folder, and InfluxDB 3 refuses to start on them. A nearly full disk makes this
  more likely: keep a few GB free.
- **Check:** `docker logs --tail 20 iiot-influxdb-1`.
- **Fix (keeps the data):** stop it, delete only the empty files, start it again:
  ```sh
  docker stop iiot-influxdb-1
  docker run --rm -v iiot_influx-data:/d alpine find /d/data -type f -size 0 -print -delete
  docker start iiot-influxdb-1
  ```
- **Last resort:** `make clean && make up` (fresh database; the simulators refill it in minutes).
- Seen on 2026-12-17: 1 empty catalog file and 27 empty WAL files; the fix above recovered it.

## Values are frozen, or features stopped, after the computer's clock jumped
- **Why:** with dual boot (Windows + Linux), Windows may set the hardware clock to local time. Linux
  then starts hours off until NTP corrects it, and readings written meanwhile carry wrong timestamps.
- **What the system does now:** queries ignore rows stamped more than 60 s in the future
  (`MAX_CLOCK_SKEW_S` in `libs/common/src/iiot_common/storage.py`), and the Feature Service restarts
  a device's window when its clock goes back by more than a window (`clock_resets` in
  `curl -s 127.0.0.1:8003/stats`).
- **Prevent it:** on Linux, `timedatectl` should show "System clock synchronized: yes". On a
  Windows dual boot, either set Windows to keep the hardware clock in UTC, or run
  `timedatectl set-local-rtc 1` on Linux.

## A new service can't log in to MQTT ("Not authorized")
- The broker reloads passwords and ACLs on `make up` (HUP). If you edited the ACL by hand, run `make up` again.

## The assistant says "not configured" or "not reachable"
- "Not configured": add `ANTHROPIC_API_KEY=...` to `.env`, then run `make up`.
- "Not reachable / model unavailable": check `make logs` for `agent`. The cause of connection errors
  is logged (`cause=`).

## A proposal can't be approved
- Only `maintenance` and `admin` can approve. Proposals expire after 30 minutes and can be decided
  only once. Every decision is in the agent's audit log:
  `docker compose -f deploy/compose/compose.yaml --env-file .env exec agent tail /data/audit.jsonl`.

## CI fails on "Scan … image"
- Trivy found a fixable HIGH/CRITICAL CVE. Usually rebuilding picks up Debian fixes (the Dockerfile
  runs `apt-get upgrade`). Otherwise update the base image digest or the affected dependency.
