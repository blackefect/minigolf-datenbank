FROM python:3.13-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /app
COPY *.py schema.sql digits.onnx ./
RUN python -m compileall -q .
USER nobody
ENV MINIGOLF_HOST=0.0.0.0 MINIGOLF_PORT=8081 OMP_THREAD_LIMIT=2
EXPOSE 8081
CMD ["python3", "-u", "app.py"]
