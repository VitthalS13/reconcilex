FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt \
    && useradd --create-home --uid 10001 appuser
COPY recon ./recon
COPY web ./web
COPY tests ./tests
COPY fixtures ./fixtures
COPY tools ./tools
RUN python tools/build_ui.py --check
USER 10001
EXPOSE 8000
CMD ["uvicorn", "recon.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
