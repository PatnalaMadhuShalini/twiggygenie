FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY migrations ./migrations
COPY alembic.ini .
COPY twiggy_genie_v1 ./twiggy_genie_v1
ENV PORT=8000
EXPOSE 8000
CMD ["sh","-c","alembic upgrade head && python -m backend.seed && uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
