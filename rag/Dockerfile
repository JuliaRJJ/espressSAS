FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends libxrender1 libxext6 libfreetype6 libexpat1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -c "from rdkit.Chem import Draw"
COPY graph_search ./graph_search
COPY rag ./rag
COPY llm ./llm
COPY web ./web
RUN useradd --create-home app
USER app
CMD ["uvicorn", "rag.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
