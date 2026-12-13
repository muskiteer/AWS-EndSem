"""Unit tests for the UC15 API Lambda handlers using moto."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.common.config import ApiConfig
from src.handlers.images import handle_request

REGION = "us-east-1"
TABLE_NAME = "uc15-images"
INPUT_BUCKET = "uc15-input-test"
OUTPUT_BUCKET = "uc15-output-test"


def _make_event(
    route_key: str,
    *,
    user_id: str | None = "user-alice",
    body: dict[str, Any] | None = None,
    path_params: dict[str, str] | None = None,
    query_params: dict[str, str] | None = None,
) -> dict[str, Any]:
    claims = {"sub": user_id} if user_id else {}
    return {
        "routeKey": route_key,
        "pathParameters": path_params or {},
        "queryStringParameters": query_params or {},
        "requestContext": {
            "authorizer": {"jwt": {"claims": claims}},
            "http": {"method": route_key.split(" ")[0]},
        },
        "body": json.dumps(body) if body is not None else None,
        "isBase64Encoded": False,
    }


@pytest.fixture
def aws_env():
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
        queue_url = sqs.create_queue(QueueName="uc15-main-queue")["QueueUrl"]

        cfg = ApiConfig(
            table_name=TABLE_NAME,
            input_bucket=INPUT_BUCKET,
            output_bucket=OUTPUT_BUCKET,
            queue_url=queue_url,
            state_machine_arn="",
            max_image_bytes=5 * 1024 * 1024,
            max_batch_files=10,
            max_user_images=5,
            presigned_ttl_seconds=300,
            log_level="INFO",
        )
        yield cfg, dynamodb, s3, sqs


def test_missing_jwt_claims_returns_401(aws_env):
    cfg, dynamodb, s3, sqs = aws_env
    res = handle_request(
        _make_event("GET /images", user_id=None),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert res["statusCode"] == 401
    assert json.loads(res["body"])["error"]["code"] == "UNAUTHORIZED"


def test_register_list_get_and_cross_user_isolation(aws_env):
    cfg, dynamodb, s3, sqs = aws_env
    post_res = handle_request(
        _make_event(
            "POST /images",
            user_id="user-alice",
            body={
                "files": [
                    {
                        "fileName": "../../secret/photo.png",
                        "contentType": "image/png",
                        "sizeBytes": 2048,
                    }
                ],
                "options": {
                    "grayscale": True,
                    "compress": True,
                },
            },
        ),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert post_res["statusCode"] == 201
    payload = json.loads(post_res["body"])
    item = payload["items"][0]
    image_id = item["imageId"]
    assert item["options"] == {"thumbnail": True, "grayscale": True, "compress": True}
    assert item["fileName"] == "photo.png"
    assert item["status"] == "UPLOADING"
    assert item["inputKey"] == f"users/user-alice/{image_id}/original.png"
    assert item["upload"]["fields"]["key"] == item["inputKey"]

    # Bob cannot see or fetch Alice's image
    bob_list = handle_request(
        _make_event("GET /images", user_id="user-bob"),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert bob_list["statusCode"] == 200
    assert json.loads(bob_list["body"])["items"] == []

    bob_get = handle_request(
        _make_event("GET /images/{imageId}", user_id="user-bob", path_params={"imageId": image_id}),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert bob_get["statusCode"] == 404

    # Simulate worker finishing multi-stage pipeline (thumbnail + compressed PNG)
    output_key = f"users/user-alice/{image_id}/thumb.png"
    compressed_key = f"users/user-alice/{image_id}/compressed.png"
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=output_key, Body=b"png-bytes", ContentType="image/png")
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=compressed_key, Body=b"comp-png-bytes", ContentType="image/png")
    dynamodb.Table(TABLE_NAME).update_item(
        Key={"PK": "user-alice", "SK": image_id},
        UpdateExpression=(
            "SET #s = :ready, outputKey = :ok, compressedKey = :ck, "
            "compressedSizeBytes = :cs, compressedWidth = :cw, compressedHeight = :ch, "
            "thumbSizeBytes = :ts, appliedStages = :stages, thumbWidth = :w, thumbHeight = :h"
        ),
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":ready": "READY",
            ":ok": output_key,
            ":ck": compressed_key,
            ":cs": 512,
            ":cw": 800,
            ":ch": 600,
            ":ts": 128,
            ":stages": ["GRAYSCALE", "COMPRESS", "THUMBNAIL"],
            ":w": 256,
            ":h": 192,
        },
    )

    alice_get = handle_request(
        _make_event("GET /images/{imageId}", user_id="user-alice", path_params={"imageId": image_id}),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert alice_get["statusCode"] == 200
    alice_item = json.loads(alice_get["body"])
    assert alice_item["status"] == "READY"
    assert alice_item["options"] == {"thumbnail": True, "grayscale": True, "compress": True}
    assert alice_item["appliedStages"] == ["GRAYSCALE", "COMPRESS", "THUMBNAIL"]
    assert alice_item["compressedSizeBytes"] == 512
    assert alice_item["compressedWidth"] == 800
    assert alice_item["compressedHeight"] == 600
    assert alice_item["thumbSizeBytes"] == 128
    assert OUTPUT_BUCKET in alice_item["thumbnailUrl"]
    assert output_key in alice_item["thumbnailUrl"]
    assert "photo-thumb.png" in alice_item["thumbnailDownloadUrl"]
    assert compressed_key in alice_item["compressedUrl"]
    assert "photo-compressed.png" in alice_item["compressedDownloadUrl"]


def test_validation_rejects_oversized_unsupported_and_quota(aws_env):
    cfg, dynamodb, s3, sqs = aws_env

    # Oversized
    oversized = handle_request(
        _make_event(
            "POST /images",
            body={"files": [{"fileName": "big.jpg", "contentType": "image/jpeg", "sizeBytes": 99999999}]},
        ),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert oversized["statusCode"] == 400
    assert json.loads(oversized["body"])["error"]["code"] == "FILE_TOO_LARGE"

    # Unsupported MIME
    bad_mime = handle_request(
        _make_event(
            "POST /images",
            body={"files": [{"fileName": "doc.pdf", "contentType": "application/pdf", "sizeBytes": 100}]},
        ),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert bad_mime["statusCode"] == 400
    assert json.loads(bad_mime["body"])["error"]["code"] == "UNSUPPORTED_MEDIA_TYPE"

    # Quota exceeded (max_user_images = 5)
    files = [{"fileName": f"img{i}.jpg", "contentType": "image/jpeg", "sizeBytes": 100} for i in range(6)]
    quota = handle_request(
        _make_event("POST /images", body={"files": files}),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert quota["statusCode"] == 429
    assert json.loads(quota["body"])["error"]["code"] == "USER_QUOTA_EXCEEDED"


def test_retry_and_delete(aws_env):
    cfg, dynamodb, s3, sqs = aws_env
    post_res = handle_request(
        _make_event(
            "POST /images",
            user_id="user-alice",
            body={"files": [{"fileName": "pic.webp", "contentType": "image/webp", "sizeBytes": 512}]},
        ),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    item = json.loads(post_res["body"])["items"][0]
    image_id = item["imageId"]
    input_key = item["inputKey"]

    # Put original object and mark FAILED
    s3.put_object(Bucket=INPUT_BUCKET, Key=input_key, Body=b"raw-bytes")
    dynamodb.Table(TABLE_NAME).update_item(
        Key={"PK": "user-alice", "SK": image_id},
        UpdateExpression="SET #s = :failed, errorCode = :err",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":failed": "FAILED", ":err": "TRANSIENT_TIMEOUT"},
    )

    retry_res = handle_request(
        _make_event(
            "POST /images/{imageId}/retry",
            user_id="user-alice",
            path_params={"imageId": image_id},
        ),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert retry_res["statusCode"] == 202
    assert json.loads(retry_res["body"])["status"] == "QUEUED"

    msgs = sqs.receive_message(QueueUrl=cfg.queue_url, MaxNumberOfMessages=1).get("Messages", [])
    assert len(msgs) == 1
    assert json.loads(msgs[0]["Body"])["detail"]["object"]["key"] == input_key

    # Delete removes DB item and S3 objects
    del_res = handle_request(
        _make_event(
            "DELETE /images/{imageId}",
            user_id="user-alice",
            path_params={"imageId": image_id},
        ),
        cfg=cfg,
        dynamodb_resource=dynamodb,
        s3_client=s3,
        sqs_client=sqs,
    )
    assert del_res["statusCode"] == 200
    assert "Contents" not in s3.list_objects_v2(Bucket=INPUT_BUCKET, Prefix=input_key)
