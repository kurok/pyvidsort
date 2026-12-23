# No host volumes, Docker socket, private media or published ports required.
FROM python:3.13-slim-trixie AS base
ENV CHROME_PATH=/usr/bin/chromium PYTHONDONTWRITEBYTECODE=1
WORKDIR /checks
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home reviewer
RUN python -m pip install --no-cache-dir 'numpy>=1.24'

FROM base AS core
COPY pyvidsort ./pyvidsort
COPY pyvidsort.py ./
COPY tests ./tests
COPY tools ./tools
USER reviewer
CMD ["python", "-m", "unittest", "-q"]

FROM base AS metadata
RUN apt-get update && apt-get install -y --no-install-recommends libimage-exiftool-perl mkvtoolnix mediainfo \
    && rm -rf /var/lib/apt/lists/*
COPY pyvidsort ./pyvidsort
COPY pyvidsort.py ./
COPY tests ./tests
COPY tools ./tools
USER reviewer
CMD ["python", "-m", "unittest", "-q", "tests.test_embed"]

FROM base AS full
RUN apt-get update && apt-get install -y --no-install-recommends chromium \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir --only-binary=:all: 'silero-vad-lite>=0.4,<0.5' playwright
COPY pyproject.toml README.md LICENSE ./
COPY pyvidsort ./pyvidsort
RUN python -m pip install --no-cache-dir '.[audio]'
COPY pyvidsort.py ./
COPY tests ./tests
COPY tools ./tools
USER reviewer
CMD ["sh", "-ec", "python -m unittest -q && python -m tools.check_web && python -m tools.observe_lookup --check && python -m tools.label_review --check"]
