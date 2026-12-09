FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    XORLOOM_DB=/data/xorloom.sqlite

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY static ./static
COPY fixtures ./fixtures

RUN mkdir -p /data

EXPOSE 14911

CMD ["uvicorn", "xorloom.app:app", "--host", "0.0.0.0", "--port", "14911", "--app-dir", "backend"]