FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    GLOG_minloglevel=2 \
    TF_CPP_MIN_LOG_LEVEL=3 \
    PITCH_ANALYZER_DATA=/data \
    PITCH_ANALYZER_MODEL=/app/models/pose_landmarker_heavy.task \
    HOST=0.0.0.0 \
    PORT=8080

# ffmpeg: video in/out. libegl1/libgles2/libgl1: loaded by MediaPipe. Fonts: the overlay.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg libegl1 libgles2 libgl1 libglib2.0-0 fonts-inter fonts-dejavu-core curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

# Bake the pose model into the image so it works offline.
RUN mkdir -p models \
 && curl -fsSL -o models/pose_landmarker_heavy.task \
    https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/latest/pose_landmarker_heavy.task

COPY pyproject.toml README.md ./
COPY pitch_analyzer ./pitch_analyzer
RUN pip install --no-deps .

VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD curl -fs http://localhost:8080/api/health || exit 1
CMD ["pitch-analyzer-ui"]
