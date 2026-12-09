FROM python:3.11-slim

WORKDIR /app
RUN pip install --no-cache-dir httpx==0.29.0 prometheus-client==0.26.0
COPY docker_stats_exporter.py .

EXPOSE 9323
CMD ["python", "-u", "docker_stats_exporter.py"]
