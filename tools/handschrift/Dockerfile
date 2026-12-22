FROM python:3.13-slim
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && pip install --no-cache-dir "numpy==2.*" opencv-python-headless onnx pillow onnxscript
WORKDIR /w
