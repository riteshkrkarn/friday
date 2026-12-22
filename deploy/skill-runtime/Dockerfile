# syntax=docker/dockerfile:1
# Build with this directory as the context. Never include a Friday profile or .env.
FROM python:3.12-slim
ADD --checksum=sha256:89a17f6db42596a91368459a185f62fe5e1c4d24fbb7d388b19f14a54411710d https://codeload.github.com/ethanplusai/sellbird/tar.gz/b9787e43dd06f75fb000b42aab8cd611fd93abb4 /build/sellbird.tar.gz
ADD --checksum=sha256:55d3a6ddb2172152d1f75affd2a7fe3f666671b4908e61557e9760029dc1e09a https://codeload.github.com/Panniantong/agent-reach/tar.gz/1571cbd75eab08709e5ae3781d9e14a2b0ffd893 /build/reach.tar.gz
RUN python -m pip install --no-cache-dir /build/sellbird.tar.gz /build/reach.tar.gz
COPY worker.py /opt/friday/worker.py
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
WORKDIR /tmp
USER 65534:65534
ENTRYPOINT ["python", "-I", "-B", "-u", "/opt/friday/worker.py"]
