# Service Twin: one container, Python standard library only (no pip install step).
FROM python:3.12-slim
RUN useradd --system --uid 10001 servicetwin && mkdir /data && chown servicetwin /data
WORKDIR /app
COPY --chown=servicetwin app.py ./
COPY --chown=servicetwin integration ./integration
COPY --chown=servicetwin static ./static
ENV HOST=0.0.0.0 \
    PORT=8000 \
    DB_PATH=/data/servicetwin.sqlite \
    TRUST_PROXY=1 \
    PYTHONUNBUFFERED=1
USER servicetwin
EXPOSE 8000
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=3s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"
CMD ["python", "app.py"]
