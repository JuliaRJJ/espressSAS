FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY rag ./rag
COPY llm ./llm
COPY web ./web
RUN useradd --create-home app
USER app
CMD ["uvicorn", "rag.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
