FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    MIXLAB_AUDIO_PYTHON=/opt/audio/bin/python \
    MIXLAB_AUDIO_INPUT=/media/music \
    MIXLAB_AUDIO_ANALYSIS=/state/analysis \
    MIXLAB_JOB_DIR=/state/jobs
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg rubberband-cli libsndfile1 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m venv /opt/backend && python -m venv /opt/audio
COPY backend/requirements.lock.txt /tmp/backend.txt
COPY audio_engine/requirements.lock.txt /tmp/audio.txt
RUN /opt/backend/bin/pip install --no-cache-dir -r /tmp/backend.txt \
    && /opt/audio/bin/pip install --no-cache-dir -r /tmp/audio.txt \
    && /opt/backend/bin/pip check && /opt/audio/bin/pip check
COPY backend backend
COPY audio_engine audio_engine
COPY scripts/check_environment.py scripts/smoke_audio_jobs.py scripts/
RUN /opt/backend/bin/python scripts/check_environment.py backend \
    && /opt/audio/bin/python scripts/check_environment.py audio \
    && groupadd --gid 10001 mixlab && useradd --uid 10001 --gid 10001 --no-create-home mixlab \
    && mkdir -p /state/analysis /state/jobs /media/music /app/research/data /tmp/mixlab-cache \
    && chown -R mixlab:mixlab /state /tmp/mixlab-cache
ENV NUMBA_CACHE_DIR=/tmp/mixlab-cache HOME=/tmp
USER mixlab
EXPOSE 8877
CMD ["/opt/backend/bin/python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8877"]
