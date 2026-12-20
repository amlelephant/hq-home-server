# Voice memos to text, on hq's CPU. No network at run time; the model comes from /models, read only.
# 3.12, not the newest: faster-whisper needs onnxruntime, which has no build for the newest Python yet
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN pip install --no-cache-dir faster-whisper==1.1.1
COPY listen.py /app/listen.py
USER 10002:10002
ENV HOME=/tmp
ENTRYPOINT ["python", "-I", "-B", "/app/listen.py"]
