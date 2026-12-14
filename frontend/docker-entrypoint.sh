#!/bin/sh
set -eu

json_escape() {
  printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

API_BASE_URL_ESC=$(json_escape "${API_BASE_URL:-}")
AWS_REGION_ESC=$(json_escape "${AWS_REGION:-us-east-1}")
COGNITO_USER_POOL_ID_ESC=$(json_escape "${COGNITO_USER_POOL_ID:-}")
COGNITO_CLIENT_ID_ESC=$(json_escape "${COGNITO_CLIENT_ID:-}")
MAX_IMAGE_BYTES_VAL="${MAX_IMAGE_BYTES:-10485760}"
MAX_BATCH_FILES_VAL="${MAX_BATCH_FILES:-10}"

cat > /tmp/config.json <<EOF
{
  "apiBaseUrl": "${API_BASE_URL_ESC}",
  "awsRegion": "${AWS_REGION_ESC}",
  "cognitoUserPoolId": "${COGNITO_USER_POOL_ID_ESC}",
  "cognitoClientId": "${COGNITO_CLIENT_ID_ESC}",
  "maxImageBytes": ${MAX_IMAGE_BYTES_VAL},
  "maxBatchFiles": ${MAX_BATCH_FILES_VAL}
}
EOF

exec nginx -g "daemon off;"
