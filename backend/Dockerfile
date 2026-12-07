FROM python:3.12-slim-bookworm AS system
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -m 0700 -o 65534 -g 65534 /var/lib/sentinel/sources
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install 'pip==26.3' 'setuptools==83.0.0'

FROM system AS code
COPY requirements.txt .
COPY sentinel ./sentinel
COPY migrations ./migrations
COPY smoke.py smoke_m2.py smoke_auth_workflow.py ./
COPY smoke_m3*.py ./
COPY smoke_m4.py smoke_m5.py smoke_m6.py audit_submission.py smoke_linked_sources.py ./

FROM code AS baseline
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt
USER 65534:65534

FROM system AS models
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.13.0+cpu' 'torchvision==0.28.0+cpu' \
    && pip install 'docling-slim[cli,format-pdf,models-local]==2.156.0' 'transformers==5.25.1' \
    && docling-tools models download layout tableformer -o /opt/docling-models \
    && find /opt/docling-models -name .cache -prune -o -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d ' ' -f1 > /opt/docling-models.sha256
ENV SENTINEL_DOCLING_MODELS=/opt/docling-models HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1

FROM models AS docling
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt \
    'docling-slim[convert-core]==2.156.0' 'opencv-python-headless==5.1.0.95' 'filelock==4.3.3'
COPY --from=code /app/sentinel/__init__.py /app/sentinel/admin.py /app/sentinel/db.py /app/sentinel/docling_layout.py /app/sentinel/extract.py /app/sentinel/drawing.py /app/sentinel/storage.py ./sentinel/
COPY --from=code /app/smoke_m2.py ./
USER 65534:65534
RUN --network=none OMP_THREAD_LIMIT=2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 python smoke_m2.py layout
COPY --from=code /app /app

FROM docling
