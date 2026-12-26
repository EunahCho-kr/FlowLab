FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY members.py normalize.py projects.py main.py ./
CMD ["python", "-u", "main.py"]
