# PaperForge 论文工坊 —— 生产可用单镜像（Web SPA + HTTP API + CLI + SDK 文档）
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONIOENCODING=utf-8 \
    PAPERFORGE_DATA_DIR=/data \
    PAPERFORGE_PUBLIC_BASE_URL=http://127.0.0.1:8000

WORKDIR /app

# 中文字体由 reportlab 内置 CID 字体（STSong-Light）提供，无需额外安装字体包
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE ./
COPY paperforge ./paperforge

RUN pip install --upgrade pip \
    && pip install . \
    && useradd --create-home --uid 10001 paperforge \
    && mkdir -p /data \
    && chown -R paperforge:paperforge /data /app

USER paperforge
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

# 生产建议：通过环境变量设置 PAPERFORGE_SECRET_KEY / PAPERFORGE_ADMIN_PASSWORD / 支付与 PaperPass 配置
CMD ["paperforge", "serve", "--host", "0.0.0.0", "--port", "8000"]