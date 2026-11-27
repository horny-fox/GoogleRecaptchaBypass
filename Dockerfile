FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    DOCKER=1 \
    CHROME_PATH=/usr/bin/chromium \
    HOST=0.0.0.0 \
    PORT=8790

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    ffmpeg \
    flac \
    xvfb \
    xauth \
    fonts-liberation \
    ca-certificates \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY RecaptchaSolver.py cryptomus_pay.py ghostvps_test.py ghostvps_order.py server.py ./

EXPOSE 8790

CMD ["xvfb-run", "-a", "--server-args=-screen 0 1280x900x24", "python", "server.py"]
