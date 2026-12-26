FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backfill.py projects.py ./
ENTRYPOINT ["python", "-u", "backfill.py"]
