# El hub en una caja. La arma `start.py` (ver compose.yaml), y de ella salen el que recibe y el que trabaja.

# La página se arma en otra caja, que después se tira: Node no hace falta para atender.
FROM node:26.13-slim AS page
WORKDIR /build/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY circuit/shop/pictures ../circuit/shop/pictures
COPY web ./
RUN npm run build

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app
COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt
RUN useradd --no-create-home --uid 1000 hub

COPY hub hub
COPY run_hub.py ./
COPY --from=page /build/web/dist web/dist

USER hub
