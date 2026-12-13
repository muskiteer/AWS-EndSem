# API Design & DynamoDB Data Model

## Authentication

All routes on API Gateway HTTP API v2 require a valid Cognito JWT (`Authorization: Bearer <idToken>`).
The API Lambda (`api/src/common/auth.py`) derives `userId` strictly from `event.requestContext.authorizer.jwt.claims.sub` and never accepts `userId` from query parameters or request bodies.

## Endpoints

| Method & Route | Purpose |
|---|---|
| `POST /images` | Validates batch (1–10 files, `image/jpeg` / `image/png` / `image/webp`, `<= MAX_IMAGE_BYTES`, per-user quota) and optional `options` (`grayscale`, `compress`; `thumbnail` is always mandatory). Creates DynamoDB records in `UPLOADING` and returns `imageId` + scoped S3 presigned POSTs (`key = users/{userId}/{imageId}/original.{ext}`). |
| `GET /images` | Queries DynamoDB by `PK = userId` (`ScanIndexForward = false` using ULID `SK`, paginated via `nextToken`). Generates fresh short-lived presigned GET URLs (`300s`) for `READY` thumbnails (`thumbnailUrl`) and compressed outputs (`compressedUrl`). |
| `GET /images/{imageId}` | Fetches `(PK=userId, SK=imageId)` after ownership verification and returns fresh presigned GET URL if `READY`. |
| `DELETE /images/{imageId}` | Verifies ownership, deletes DynamoDB item, and deletes original/thumbnail S3 objects if present. |
| `POST /images/{imageId}/retry` | Verifies ownership and `FAILED` state (below retry limit), verifies original object exists in `s3-input`, conditionally transitions `FAILED -> QUEUED`, and enqueues a retry event on SQS. |

## DynamoDB Schema

- **Partition Key (`PK`):** `userId` (Cognito `sub`)
- **Sort Key (`SK`):** `imageId` (26-char lexicographically sortable ULID)
- **Attributes:** `status` (`UPLOADING`, `QUEUED`, `PROCESSING`, `READY`, `FAILED`), `fileName`, `contentType`, `sizeBytes`, `inputKey`, `outputKey` (`thumb.png`), `compressedKey` (`compressed.png`), `compressedSizeBytes`, `compressedWidth`, `compressedHeight`, `thumbWidth`, `thumbHeight`, `thumbSizeBytes`, `appliedStages`, `options`, `createdAt`, `updatedAt`, `attemptCount`, `errorCode`, `workerId`, `leaseExpiresAt`.
- **No expiring URLs stored:** Presigned GET URLs are generated dynamically on read for `READY` items.
