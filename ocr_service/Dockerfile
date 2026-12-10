FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/home/ocr

WORKDIR /app

ARG APT_MIRROR=https://mirrors.aliyun.com
RUN sed -i \
      -e "s|http://deb.debian.org/debian-security|${APT_MIRROR}/debian-security|g" \
      -e "s|http://deb.debian.org/debian|${APT_MIRROR}/debian|g" \
      /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      libgl1 \
      libglib2.0-0 \
      libgomp1 \
      libsm6 \
      libxext6 \
      libxrender1 \
 && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10002 ocr \
 && useradd --uid 10002 --gid 10002 --create-home --shell /usr/sbin/nologin ocr

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
COPY requirements.txt ./
RUN PIP_INDEX_URL="${PIP_INDEX_URL}" pip install --upgrade pip \
 && PIP_INDEX_URL="${PIP_INDEX_URL}" pip install --retries 20 --timeout 120 -r requirements.txt

COPY app.py result_parser.py ./
RUN mkdir -p /home/ocr/.paddlex \
 && chown -R ocr:ocr /app /home/ocr

USER ocr
EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=10s --start-period=10m --retries=3 \
    CMD python -c "import urllib.request; raise SystemExit(0 if urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=5).getcode() == 200 else 1)"

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001"]
