"""Unit tests for the UC15 ECS Fargate multi-stage image processing worker."""

from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import boto3
import pytest
from moto import mock_aws
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dataclasses import replace

from src.config import WorkerConfig
from src.processor import InvalidImageError
from src.worker import execute_stage, process_message, run_oneshot_stage

REGION = "us-east-1"
TABLE_NAME = "uc15-images"
INPUT_BUCKET = "uc15-input-test"
OUTPUT_BUCKET = "uc15-output-test"


def _make_png_bytes(width: int = 800, height: int = 600) -> bytes:
    img = Image.new("RGB", (width, height), color=(24, 118, 210))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _eb_message(bucket: str, key: str, receipt_handle: str = "rh-1") -> dict[str, Any]:
    return {
        "MessageId": "msg-123",
        "ReceiptHandle": receipt_handle,
        "Body": json.dumps(
            {
                "source": "aws.s3",
                "detail-type": "Object Created",
                "detail": {
                    "bucket": {"name": bucket},
                    "object": {"key": key},
                },
            }
        ),
    }


def _sfn_message(
    *,
    stage: str,
    user_id: str,
    image_id: str,
    source_bucket: str,
    source_key: str,
    task_token: str = "tok-abc",
) -> dict[str, Any]:
    return {
        "MessageId": f"msg-{stage.lower()}",
        "ReceiptHandle": f"rh-{stage.lower()}",
        "Body": json.dumps(
            {
                "source": "uc15.stepfunctions",
                "stage": stage,
                "taskToken": task_token,
                "userId": user_id,
                "imageId": image_id,
                "sourceBucket": source_bucket,
                "sourceKey": source_key,
            }
        ),
    }


@pytest.fixture
def worker_env():
    with mock_aws():
        dynamodb = boto3.resource("dynamodb", region_name=REGION)
        dynamodb.create_table(
            TableName=TABLE_NAME,
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        s3 = boto3.client("s3", region_name=REGION)
        s3.create_bucket(Bucket=INPUT_BUCKET)
        s3.create_bucket(Bucket=OUTPUT_BUCKET)
        sqs = boto3.client("sqs", region_name=REGION)
        queue_url = sqs.create_queue(QueueName="uc15-main")["QueueUrl"]

        cfg = WorkerConfig(
            queue_url=queue_url,
            input_bucket=INPUT_BUCKET,
            output_bucket=OUTPUT_BUCKET,
            table_name=TABLE_NAME,
            aws_region=REGION,
            worker_stage="ALL",
            run_mode="POLL",
            max_image_bytes=2 * 1024 * 1024,
            max_pixels=4_000_000,
            thumb_max_size=256,
            poll_wait_seconds=1,
            visibility_timeout_seconds=60,
            lease_seconds=60,
            log_level="INFO",
            worker_id="test-worker-1",
        )
        yield cfg, sqs, s3, dynamodb


def test_step_functions_multistage_grayscale_compress_and_thumbnail(worker_env):
    cfg, sqs, s3, dynamodb = worker_env
    user_id, image_id = "user-1", "01JMULTI123456789"
    input_key = f"users/{user_id}/{image_id}/original.png"

    dynamodb.Table(TABLE_NAME).put_item(
        Item={
            "PK": user_id,
            "SK": image_id,
            "status": "QUEUED",
            "options": {"thumbnail": True, "grayscale": True, "compress": True},
            "attemptCount": 0,
        }
    )
    s3.put_object(Bucket=INPUT_BUCKET, Key=input_key, Body=_make_png_bytes(800, 400))

    sfn_mock = MagicMock()

    # Stage 1: GRAYSCALE
    assert process_message(
        _sfn_message(
            stage="GRAYSCALE",
            user_id=user_id,
            image_id=image_id,
            source_bucket=INPUT_BUCKET,
            source_key=input_key,
            task_token="tok-1",
        ),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
        sfn_client=sfn_mock,
    )
    bw_output = json.loads(sfn_mock.send_task_success.call_args.kwargs["output"])
    assert bw_output["sourceBucket"] == OUTPUT_BUCKET
    assert bw_output["sourceKey"] == f"users/{user_id}/{image_id}/stage_bw.png"

    # Stage 2: COMPRESS (reads grayscale intermediate)
    assert process_message(
        _sfn_message(
            stage="COMPRESS",
            user_id=user_id,
            image_id=image_id,
            source_bucket=bw_output["sourceBucket"],
            source_key=bw_output["sourceKey"],
            task_token="tok-2",
        ),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
        sfn_client=sfn_mock,
    )
    comp_output = json.loads(sfn_mock.send_task_success.call_args.kwargs["output"])
    assert comp_output["compressedKey"] == f"users/{user_id}/{image_id}/compressed.png"
    assert comp_output["compressedSizeBytes"] > 0
    assert comp_output["compressedWidth"] == 800
    assert comp_output["compressedHeight"] == 400

    # Stage 3: THUMBNAIL (mandatory)
    assert process_message(
        _sfn_message(
            stage="THUMBNAIL",
            user_id=user_id,
            image_id=image_id,
            source_bucket=bw_output["sourceBucket"],
            source_key=bw_output["sourceKey"],
            task_token="tok-3",
        ),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
        sfn_client=sfn_mock,
    )

    item = dynamodb.Table(TABLE_NAME).get_item(Key={"PK": user_id, "SK": image_id})["Item"]
    assert item["status"] == "READY"
    assert item["appliedStages"] == ["GRAYSCALE", "COMPRESS", "THUMBNAIL"]
    assert item["compressedKey"] == f"users/{user_id}/{image_id}/compressed.png"
    assert item["outputKey"] == f"users/{user_id}/{image_id}/thumb.png"

    comp_obj = s3.get_object(Bucket=OUTPUT_BUCKET, Key=item["compressedKey"])
    comp_bytes = comp_obj["Body"].read()
    assert len(comp_bytes) == int(item["compressedSizeBytes"])
    with Image.open(io.BytesIO(comp_bytes)) as comp_img:
        assert comp_img.format == "PNG"
        assert comp_img.size == (800, 400)

    thumb_obj = s3.get_object(Bucket=OUTPUT_BUCKET, Key=item["outputKey"])
    thumb_bytes = thumb_obj["Body"].read()
    assert len(thumb_bytes) == int(item["thumbSizeBytes"])
    with Image.open(io.BytesIO(thumb_bytes)) as thumb_img:
        assert thumb_img.format == "PNG"
        assert thumb_img.size == (256, 128)
        # Verify grayscale channels (R == G == B)
        r, g, b = thumb_img.convert("RGB").getpixel((10, 10))
        assert r == g == b


def test_step_functions_corrupt_image_calls_send_task_failure(worker_env):
    cfg, sqs, s3, dynamodb = worker_env
    user_id, image_id = "user-1", "01JSFNCORRUPT123"
    input_key = f"users/{user_id}/{image_id}/original.jpg"

    dynamodb.Table(TABLE_NAME).put_item(
        Item={"PK": user_id, "SK": image_id, "status": "QUEUED", "attemptCount": 0}
    )
    s3.put_object(Bucket=INPUT_BUCKET, Key=input_key, Body=b"invalid-bytes")
    sfn_mock = MagicMock()

    ack = process_message(
        _sfn_message(
            stage="THUMBNAIL",
            user_id=user_id,
            image_id=image_id,
            source_bucket=INPUT_BUCKET,
            source_key=input_key,
            task_token="tok-bad",
        ),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
        sfn_client=sfn_mock,
    )
    assert ack is True
    sfn_mock.send_task_failure.assert_called_once_with(
        taskToken="tok-bad",
        error="InvalidImageError",
        cause="CORRUPT_IMAGE",
    )
    item = dynamodb.Table(TABLE_NAME).get_item(Key={"PK": user_id, "SK": image_id})["Item"]
    assert item["status"] == "FAILED"
    assert item["errorCode"] == "CORRUPT_IMAGE"


def test_valid_direct_image_produces_png_thumbnail_and_ready_state(worker_env):
    cfg, sqs, s3, dynamodb = worker_env
    user_id, image_id = "user-1", "01JABCD1234567890"
    input_key = f"users/{user_id}/{image_id}/original.png"

    dynamodb.Table(TABLE_NAME).put_item(
        Item={"PK": user_id, "SK": image_id, "status": "UPLOADING", "attemptCount": 0}
    )
    s3.put_object(Bucket=INPUT_BUCKET, Key=input_key, Body=_make_png_bytes(800, 400))

    ack = process_message(
        _eb_message(INPUT_BUCKET, input_key),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
    )
    assert ack is True

    item = dynamodb.Table(TABLE_NAME).get_item(Key={"PK": user_id, "SK": image_id})["Item"]
    assert item["status"] == "READY"
    assert item["outputKey"] == f"users/{user_id}/{image_id}/thumb.png"
    assert item["thumbWidth"] == 256
    assert item["thumbHeight"] == 128


def test_duplicate_event_is_idempotent(worker_env):
    cfg, sqs, s3, dynamodb = worker_env
    user_id, image_id = "user-1", "01JDUP1234567890"
    input_key = f"users/{user_id}/{image_id}/original.png"

    dynamodb.Table(TABLE_NAME).put_item(
        Item={"PK": user_id, "SK": image_id, "status": "READY", "attemptCount": 1}
    )

    ack = process_message(
        _eb_message(INPUT_BUCKET, input_key),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
    )
    assert ack is True
    item = dynamodb.Table(TABLE_NAME).get_item(Key={"PK": user_id, "SK": image_id})["Item"]
    assert item["attemptCount"] == 1


def test_expired_lease_allows_recovery_by_another_worker(worker_env):
    cfg, sqs, s3, dynamodb = worker_env
    user_id, image_id = "user-1", "01JSTALE12345678"
    input_key = f"users/{user_id}/{image_id}/original.png"

    dynamodb.Table(TABLE_NAME).put_item(
        Item={
            "PK": user_id,
            "SK": image_id,
            "status": "PROCESSING",
            "workerId": "crashed-worker",
            "leaseExpiresAt": int(time.time()) - 30,
            "attemptCount": 1,
        }
    )
    s3.put_object(Bucket=INPUT_BUCKET, Key=input_key, Body=_make_png_bytes(512, 512))

    ack = process_message(
        _eb_message(INPUT_BUCKET, input_key),
        cfg=cfg,
        sqs_client=sqs,
        s3_client=s3,
        dynamodb_resource=dynamodb,
    )
    assert ack is True
    item = dynamodb.Table(TABLE_NAME).get_item(Key={"PK": user_id, "SK": image_id})["Item"]
    assert item["status"] == "READY"
    assert item["attemptCount"] == 2


def test_stage_pinned_oneshot_containers_and_mismatch_guard(worker_env, monkeypatch):
    cfg, _sqs, s3, dynamodb = worker_env
    user_id, image_id = "user-1", "01JPINS1234567890"
    input_key = f"users/{user_id}/{image_id}/original.png"

    dynamodb.Table(TABLE_NAME).put_item(
        Item={"PK": user_id, "SK": image_id, "status": "QUEUED", "attemptCount": 0}
    )
    s3.put_object(Bucket=INPUT_BUCKET, Key=input_key, Body=_make_png_bytes(600, 300))

    # Pinned THUMBNAIL container rejects GRAYSCALE stage
    thumb_cfg = replace(cfg, worker_stage="THUMBNAIL", run_mode="POLL")
    with pytest.raises(InvalidImageError) as exc_info:
        execute_stage(
            stage="GRAYSCALE",
            user_id=user_id,
            image_id=image_id,
            source_bucket=INPUT_BUCKET,
            source_key=input_key,
            cfg=thumb_cfg,
            s3_client=s3,
            dynamodb_resource=dynamodb,
        )
    assert exc_info.value.error_code == "STAGE_MISMATCH"

    # Pinned GRAYSCALE container runs in ONESHOT mode via env vars
    dynamodb.Table(TABLE_NAME).update_item(
        Key={"PK": user_id, "SK": image_id},
        UpdateExpression="SET #s = :q REMOVE errorCode",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":q": "QUEUED"},
    )
    monkeypatch.setenv("USER_ID", user_id)
    monkeypatch.setenv("IMAGE_ID", image_id)
    monkeypatch.setenv("SOURCE_BUCKET", INPUT_BUCKET)
    monkeypatch.setenv("SOURCE_KEY", input_key)
    bw_cfg = replace(cfg, worker_stage="GRAYSCALE", run_mode="ONESHOT")
    assert run_oneshot_stage(bw_cfg) == 0

    item = dynamodb.Table(TABLE_NAME).get_item(Key={"PK": user_id, "SK": image_id})["Item"]
    assert item["intermediateKey"] == f"users/{user_id}/{image_id}/stage_bw.png"
    assert item["appliedStages"] == ["GRAYSCALE"]
