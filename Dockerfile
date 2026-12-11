# =============================================================================
# 中文语音工坊 · Doc2Audio —— Docker 镜像（局域网 / 团队共享部署）
# -----------------------------------------------------------------------------
# 构建：docker build -t doc2audio-zh-studio:2.2.0 .
# 运行：docker run -d -p 8000:8000 -v "$PWD/data:/app/data" --name doc2audio \
#         doc2audio-zh-studio:2.2.0
#
# 说明：
# - 容器内设置 DOC2AUDIO_DOCKER=1，后端据此禁用「打开本地资源管理器」并让
#   前端自动隐藏「输出目录 / 定位」按钮；
# - 数据目录固定 /app/data，compose 里挂载到宿主 ./data 即可持久化音频、
#   字幕、读音词典、BGM 曲库、场景预设与历史记录；
# - 只有语音合成（edge-tts）需要访问外网，文档解析与音频拼接全在容器内完成；
# - 旧版 .doc 需要 LibreOffice。基础镜像不带它（约 400MB+），如确需解析 .doc，
#   请自行基于本镜像追加 `apt-get install -y libreoffice-writer`。
# =============================================================================
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # ---- 应用运行模式 ----
    DOC2AUDIO_DOCKER=1 \
    DOC2AUDIO_HOST=0.0.0.0 \
    DOC2AUDIO_PORT=8000 \
    DOC2AUDIO_DATA_DIR=/app/data \
    LANG=C.UTF-8 \
    TZ=Asia/Shanghai

WORKDIR /app

# ffmpeg：系统包比 imageio-ffmpeg 的静态二进制更适合容器（体积小、来源可追溯）；
# curl：仅用于 HEALTHCHECK，装完立刻清缓存保持镜像精简。
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

# 先只拷依赖清单，代码改动不会让依赖层缓存失效
COPY requirements.txt ./
RUN python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt

# 应用代码与前端资源（tests / dist / data 已被 .dockerignore 排除）
COPY . .

RUN mkdir -p /app/data \
    && useradd --create-home --uid 10001 doc2audio \
    && chown -R doc2audio:doc2audio /app/data

USER doc2audio

EXPOSE 8000
VOLUME ["/app/data"]

# 30s 一次探活；start-period 留出首次导入 edge-tts 的时间
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${DOC2AUDIO_PORT}/api/health" > /dev/null || exit 1

CMD ["python", "app.py", "--host", "0.0.0.0", "--port", "8000", "--no-browser"]
