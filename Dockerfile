# El hub en una caja. La arma `start.py` (ver compose.yaml), y de ella salen el que recibe y el que trabaja.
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

USER hub
