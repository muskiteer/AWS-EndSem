#!/usr/bin/env bash
set -euo pipefail

# UC15 Stress & Autoscaling Test Script
# Usage: ./stress.sh [-w COUNT] [-c CONCURRENCY] [-s small|medium|heavy] [-g] [-z] [-k] [-t TIMEOUT_SEC] [-e ENV]

WORKLOAD=50
CONCURRENCY=15
SIZE_PROFILE="heavy"
GRAYSCALE=false
COMPRESS=false
CLEANUP=false
TIMEOUT_SEC=900
TARGET_ENV="demo"

usage() {
  cat <<'EOF'
Usage: ./stress.sh [options]

Options:
  -w <count>        Total number of images to upload & process (default: 50)
  -c <concurrency>  Parallel upload threads (default: 15)
  -s <profile>      Payload: small (640x480), medium (2400x1800), heavy (4000x4000 16MP, ~187KB, default)
  -g                Enable Black & White stage (on-demand worker-grayscale)
  -z                Enable Compress PNG stage (on-demand worker-compress)
  -k                Clean up uploaded images and ephemeral Cognito users after test
  -t <seconds>      Max wait timeout for all jobs to complete (default: 900)
  -e <env>          Terraform environment directory (default: demo)
  -h                Show this help message

Examples:
  ./stress.sh                    # Default 50 heavy images (triggers SQS autoscaling)
  ./stress.sh -w 150 -c 25       # Heavy 150-image burst for sharp CloudWatch spike
  ./stress.sh -w 100 -g -z -k    # 100 heavy images with B&W + Compress + auto cleanup
EOF
}

while getopts ":w:c:s:gzkt:e:h" opt; do
  case "$opt" in
    w) WORKLOAD="$OPTARG" ;;
    c) CONCURRENCY="$OPTARG" ;;
    s) SIZE_PROFILE="$OPTARG" ;;
    g) GRAYSCALE=true ;;
    z) COMPRESS=true ;;
    k) CLEANUP=true ;;
    t) TIMEOUT_SEC="$OPTARG" ;;
    e) TARGET_ENV="$OPTARG" ;;
    h) usage; exit 0 ;;
    \?) echo "Unknown option: -$OPTARG" >&2; usage; exit 1 ;;
    :) echo "Option -$OPTARG requires an argument." >&2; usage; exit 1 ;;
  esac
done

if ! [[ "$WORKLOAD" =~ ^[0-9]+$ ]] || [ "$WORKLOAD" -lt 1 ]; then
  echo "ERROR: -w must be a positive integer (got '$WORKLOAD')." >&2
  exit 1
fi
if ! [[ "$CONCURRENCY" =~ ^[0-9]+$ ]] || [ "$CONCURRENCY" -lt 1 ]; then
  echo "ERROR: -c must be a positive integer (got '$CONCURRENCY')." >&2
  exit 1
fi
case "$SIZE_PROFILE" in
  small|medium|heavy) ;;
  *) echo "ERROR: -s must be small, medium, or heavy (got '$SIZE_PROFILE')." >&2; exit 1 ;;
esac

for cmd in aws terraform python3; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: Required CLI '$cmd' not found in PATH." >&2
    exit 1
  fi
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TF_DIR="${SCRIPT_DIR}/infrastructure/environments/${TARGET_ENV}"

if [ ! -d "$TF_DIR" ]; then
  echo "ERROR: Terraform environment directory not found: $TF_DIR" >&2
  exit 1
fi

echo "==> Loading live outputs from ${TF_DIR}..."
TF_OUT_JSON="$(terraform -chdir="$TF_DIR" output -json)"

export UC15_TF_OUT_JSON="$TF_OUT_JSON"
export UC15_WORKLOAD="$WORKLOAD"
export UC15_CONCURRENCY="$CONCURRENCY"
export UC15_SIZE_PROFILE="$SIZE_PROFILE"
export UC15_GRAYSCALE="$GRAYSCALE"
export UC15_COMPRESS="$COMPRESS"
export UC15_CLEANUP="$CLEANUP"
export UC15_TIMEOUT_SEC="$TIMEOUT_SEC"
export UC15_AWS_REGION="${AWS_REGION:-us-east-1}"

python3 - <<'PY'
import concurrent.futures
import json
import math
import os
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import zlib

tf = json.loads(os.environ["UC15_TF_OUT_JSON"])

def tf_val(key: str) -> str:
    return tf[key]["value"]

API_ENDPOINT = tf_val("api_endpoint").rstrip("/")
USER_POOL_ID = tf_val("cognito_user_pool_id")
CLIENT_ID = tf_val("cognito_client_id")
MAIN_QUEUE_URL = tf_val("sqs_main_queue_url")
DLQ_URL = tf_val("sqs_dlq_url")
CLUSTER_NAME = tf_val("ecs_cluster_name")
WORKER_SERVICE = tf_val("ecs_worker_service")
SFN_ARN = tf_val("step_functions_arn")
REGION = os.environ["UC15_AWS_REGION"]

WORKLOAD = int(os.environ["UC15_WORKLOAD"])
CONCURRENCY = int(os.environ["UC15_CONCURRENCY"])
SIZE_PROFILE = os.environ["UC15_SIZE_PROFILE"]
GRAYSCALE = os.environ["UC15_GRAYSCALE"].lower() == "true"
COMPRESS = os.environ["UC15_COMPRESS"].lower() == "true"
CLEANUP = os.environ["UC15_CLEANUP"].lower() == "true"
TIMEOUT_SEC = int(os.environ["UC15_TIMEOUT_SEC"])


def run_aws(args: list[str]) -> str:
    proc = subprocess.run(
        ["aws", "--region", REGION, *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def make_png_bytes(profile: str) -> bytes:
    """Generate a valid high-pixel RGB PNG using Python stdlib (no Pillow required locally)."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    if profile == "small":
        width, height = 640, 480
        row = b"\x00" + bytes((x * 3 % 256 for x in range(width * 3)))
        raw = row * height
        level = 6
    elif profile == "medium":
        width, height = 2400, 1800
        row = b"\x00" + bytes(((x * 5) % 256 for x in range(width * 3)))
        raw = row * height
        level = 9
    else:
        # heavy: 4000x4000 (16 MP = 48MB uncompressed RGB in Pillow) at ~187 KB over the wire
        width, height = 4000, 4000
        row = b"\x00" + bytes(((x * 7) % 256 for x in range(width * 3)))
        raw = row * height
        level = 9

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, level=level)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def create_ephemeral_user(email: str, password: str) -> str:
    run_aws([
        "cognito-idp", "admin-create-user",
        "--user-pool-id", USER_POOL_ID,
        "--username", email,
        "--user-attributes", f"Name=email,Value={email}", "Name=email_verified,Value=true",
        "--message-action", "SUPPRESS",
    ])
    run_aws([
        "cognito-idp", "admin-set-user-password",
        "--user-pool-id", USER_POOL_ID,
        "--username", email,
        "--password", password,
        "--permanent",
    ])
    out = run_aws([
        "cognito-idp", "initiate-auth",
        "--auth-flow", "USER_PASSWORD_AUTH",
        "--client-id", CLIENT_ID,
        "--auth-parameters", f"USERNAME={email},PASSWORD={password}",
        "--query", "AuthenticationResult.IdToken",
        "--output", "text",
    ])
    return out


def delete_ephemeral_user(email: str) -> None:
    subprocess.run(
        ["aws", "--region", REGION, "cognito-idp", "admin-delete-user",
         "--user-pool-id", USER_POOL_ID, "--username", email],
        capture_output=True,
        text=True,
    )


def api_request(method: str, path: str, token: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{API_ENDPOINT}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_presigned_post(presigned: dict, file_bytes: bytes, filename: str, content_type: str) -> int:
    boundary = f"----uc15stress{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for k, v in presigned["fields"].items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    req = urllib.request.Request(
        presigned["url"],
        data=body,
        method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.status


def snapshot_metrics() -> dict:
    q_raw = json.loads(run_aws([
        "sqs", "get-queue-attributes",
        "--queue-url", MAIN_QUEUE_URL,
        "--attribute-names", "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible",
        "--output", "json",
    ]))["Attributes"]
    dlq_raw = json.loads(run_aws([
        "sqs", "get-queue-attributes",
        "--queue-url", DLQ_URL,
        "--attribute-names", "ApproximateNumberOfMessages",
        "--output", "json",
    ]))["Attributes"]
    svc = json.loads(run_aws([
        "ecs", "describe-services",
        "--cluster", CLUSTER_NAME,
        "--services", WORKER_SERVICE,
        "--query", "services[0].{desired:desiredCount,running:runningCount,pending:pendingCount}",
        "--output", "json",
    ]))
    sfn_execs = json.loads(run_aws([
        "stepfunctions", "list-executions",
        "--state-machine-arn", SFN_ARN,
        "--status-filter", "RUNNING",
        "--max-items", "1000",
        "--query", "length(executions)",
        "--output", "json",
    ]))
    return {
        "visible": int(q_raw.get("ApproximateNumberOfMessages", 0)),
        "inflight": int(q_raw.get("ApproximateNumberOfMessagesNotVisible", 0)),
        "dlq": int(dlq_raw.get("ApproximateNumberOfMessages", 0)),
        "desired": int(svc["desired"]),
        "running": int(svc["running"]),
        "pending": int(svc["pending"]),
        "sfn_running": int(sfn_execs),
    }


run_id = uuid.uuid4().hex[:8]
shards = max(1, math.ceil(WORKLOAD / 100))
password = f"Stress!{run_id}9"
shard_users: list[tuple[str, str]] = []

png_bytes = make_png_bytes(SIZE_PROFILE)
png_size = len(png_bytes)
if png_size > 10 * 1024 * 1024:
    print(f"ERROR: Generated PNG ({png_size} bytes) exceeds 10MB limit.", file=sys.stderr)
    sys.exit(1)

print(
    f"==> Run ID: {run_id} | Workload: {WORKLOAD} images ({SIZE_PROFILE}: {png_size / (1024 * 1024):.2f} MB each) "
    f"| Concurrency: {CONCURRENCY} | Grayscale: {GRAYSCALE} | Compress: {COMPRESS}"
)
print(f"==> Creating {shards} ephemeral Cognito user(s) to respect 100/user quota...")
for i in range(shards):
    email = f"stress-{run_id}-{i + 1}@uc15.local"
    token = create_ephemeral_user(email, password)
    shard_users.append((email, token))

baseline = snapshot_metrics()
print(
    f"==> Baseline | SQS visible={baseline['visible']} inflight={baseline['inflight']} "
    f"dlq={baseline['dlq']} | {WORKER_SERVICE} desired={baseline['desired']} running={baseline['running']}"
)

upload_jobs: list[tuple[str, str, dict]] = []
remaining = WORKLOAD
user_idx = 0
user_allocated = 0

t_start = time.time()
print(f"==> Registering {WORKLOAD} image jobs via POST /images...")
while remaining > 0:
    if user_allocated >= 100:
        user_idx += 1
        user_allocated = 0
    batch_size = min(10, remaining, 100 - user_allocated)
    _email, token = shard_users[user_idx]
    files = [
        {
            "fileName": f"stress_{run_id}_{len(upload_jobs) + j + 1}.png",
            "contentType": "image/png",
            "sizeBytes": png_size,
        }
        for j in range(batch_size)
    ]
    res = api_request(
        "POST",
        "/images",
        token,
        {"files": files, "options": {"grayscale": GRAYSCALE, "compress": COMPRESS}},
    )
    for item in res["items"]:
        upload_jobs.append((token, item["imageId"], item["upload"]))
    remaining -= batch_size
    user_allocated += batch_size

print(f"==> Uploading {len(upload_jobs)} PNGs directly to S3 with concurrency={CONCURRENCY}...")
upload_failures = 0

def _do_upload(job: tuple[str, str, dict]) -> bool:
    _tok, img_id, presigned = job
    status = upload_presigned_post(presigned, png_bytes, f"{img_id}.png", "image/png")
    return 200 <= status < 300

with concurrent.futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
    for ok in pool.map(_do_upload, upload_jobs):
        if not ok:
            upload_failures += 1

upload_elapsed = time.time() - t_start
print(f"==> All {len(upload_jobs)} uploads finished in {upload_elapsed:.1f}s (upload failures={upload_failures}).")
print("==> Monitoring Step Functions, SQS queue depth, ECS autoscaling, and DynamoDB status...")
print(f"{'Elapsed':>8} | {'Visible':>7} | {'InFlight':>8} | {'DLQ':>4} | {'SFN_Run':>7} | {'Desired':>7} | {'Running':>7} | {'READY':>6} | {'FAILED':>6}")
print("-" * 82)

peak_visible = baseline["visible"]
peak_desired = baseline["desired"]
peak_running = baseline["running"]
final_ready = 0
final_failed = 0

try:
    while True:
        elapsed = time.time() - t_start
        m = snapshot_metrics()
        peak_visible = max(peak_visible, m["visible"])
        peak_desired = max(peak_desired, m["desired"])
        peak_running = max(peak_running, m["running"])

        ready = 0
        failed = 0
        for _email, token in shard_users:
            next_token = None
            while True:
                qs = "?limit=100" + (f"&nextToken={next_token}" if next_token else "")
                page = api_request("GET", f"/images{qs}", token)
                for it in page["items"]:
                    if it["status"] == "READY":
                        ready += 1
                    elif it["status"] == "FAILED":
                        failed += 1
                next_token = page.get("nextToken")
                if not next_token:
                    break

        final_ready = ready
        final_failed = failed

        print(
            f"{elapsed:7.1f}s | {m['visible']:7d} | {m['inflight']:8d} | {m['dlq']:4d} | "
            f"{m['sfn_running']:7d} | {m['desired']:7d} | {m['running']:7d} | {ready:6d} | {failed:6d}",
            flush=True,
        )

        if ready + failed >= len(upload_jobs) and m["visible"] == 0 and m["inflight"] == 0:
            break
        if elapsed >= TIMEOUT_SEC:
            print(f"WARNING: Timed out after {TIMEOUT_SEC}s before all items completed.", file=sys.stderr)
            break
        time.sleep(10)

    # CloudWatch SQS metrics publish on 1-minute intervals (~60-90s delay after a fast burst).
    # If the queue spiked above the scale-out threshold (>5) and drained quickly, observe briefly for alarm reaction.
    if peak_visible > 5 and peak_desired <= baseline["desired"]:
        print("==> Queue drained before 60s CloudWatch alarm window completed; observing up to 75s for ECS scale-out...")
        tail_end = time.time() + 75
        while time.time() < tail_end:
            time.sleep(10)
            elapsed = time.time() - t_start
            m = snapshot_metrics()
            peak_desired = max(peak_desired, m["desired"])
            peak_running = max(peak_running, m["running"])
            print(
                f"{elapsed:7.1f}s | {m['visible']:7d} | {m['inflight']:8d} | {m['dlq']:4d} | "
                f"{m['sfn_running']:7d} | {m['desired']:7d} | {m['running']:7d} | {final_ready:6d} | {final_failed:6d}",
                flush=True,
            )
            if m["running"] > baseline["desired"]:
                break
finally:
    if CLEANUP:
        print("==> Cleaning up uploaded test images and ephemeral Cognito user(s)...")
        def _del(job: tuple[str, str, dict]) -> None:
            tok, img_id, _ = job
            try:
                api_request("DELETE", f"/images/{img_id}", tok)
            except Exception:
                pass

        with concurrent.futures.ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
            list(pool.map(_del, upload_jobs))
        for email, _tok in shard_users:
            delete_ephemeral_user(email)
        print("==> Cleanup complete.")
    else:
        emails = ", ".join(e for e, _ in shard_users)
        print(f"==> Test artifacts kept (ephemeral Cognito user(s): {emails}). Re-run with -k to auto-clean.")

total_sec = time.time() - t_start
throughput = (final_ready / total_sec) if total_sec > 0 else 0.0
print("\n=== Stress Test Summary ===")
print(f"Submitted:            {len(upload_jobs)}")
print(f"READY:                {final_ready}")
print(f"FAILED:               {final_failed}")
print(f"Peak SQS Visible:     {peak_visible}")
print(f"Peak Worker Desired:  {peak_desired}")
print(f"Peak Worker Running:  {peak_running}")
print(f"Total Elapsed:        {total_sec:.1f}s ({throughput:.2f} images/sec)")
PY
