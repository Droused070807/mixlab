# Adds V7's one missing package to a snapshot of the existing mixlab-ai container.
ARG BASE=mixlab-ai-v7:base
FROM ${BASE}
USER 0
RUN python -m pip install --no-cache-dir scipy==1.15.3
