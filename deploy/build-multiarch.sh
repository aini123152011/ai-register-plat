#!/usr/bin/env bash
# 在 register-machine 目录执行：./deploy/build-multiarch.sh
set -euo pipefail
cd "$(dirname "$0")/.."
REGISTRY="${REGISTRY:-your-registry.example.com/rmf}"
TAG="${TAG:-latest}"
API_PLATFORMS="${API_PLATFORMS:-linux/amd64,linux/arm64}"
# 若 Camoufox 无 arm64 包，设置 CAPTCHA_PLATFORMS=linux/amd64
CAPTCHA_PLATFORMS="${CAPTCHA_PLATFORMS:-linux/amd64,linux/arm64}"
BUILD_HTTP_PROXY="${BUILD_HTTP_PROXY:-}"
BUILD_HTTPS_PROXY="${BUILD_HTTPS_PROXY:-}"

docker buildx create --name rmf-multi --use 2>/dev/null || docker buildx use rmf-multi

docker buildx build --platform "$API_PLATFORMS" \
  -f deploy/Dockerfile.api -t "${REGISTRY}/rmf-api:${TAG}" --push .

# CACHEBUST 保证每次构建重新 camoufox fetch（不钉版本，取当时最新）
CACHEBUST="${CACHEBUST:-$(date +%s)}"

docker buildx build --platform "$CAPTCHA_PLATFORMS" \
  -f deploy/Dockerfile.captcha \
  --build-arg "HTTP_PROXY=${BUILD_HTTP_PROXY}" \
  --build-arg "HTTPS_PROXY=${BUILD_HTTPS_PROXY}" \
  --build-arg "CACHEBUST=${CACHEBUST}" \
  -t "${REGISTRY}/rmf-captcha:${TAG}" --push .

echo "done ${REGISTRY}/rmf-api:${TAG} ${REGISTRY}/rmf-captcha:${TAG}"