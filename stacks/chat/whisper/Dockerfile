# Voice memos to text, on hq's CPU. No network at run time; the model comes from /models, read only.
# 3.12, not the newest: faster-whisper needs onnxruntime, which has no build for the newest Python yet
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
# Every library is pinned, not just the first: newer av and huggingface_hub releases broke faster-whisper on a rebuild.
# To update: raise faster-whisper, then check that a real voice memo still comes back as text.
RUN pip install --no-cache-dir --only-binary :all: \
  anyio==4.17.0 av==17.0.0 click==8.5.1 ctranslate2==4.9.5 \
  faster-whisper==1.2.1 filelock==4.7.0 flatbuffers==26.12.11 fsspec==2026.9.0 \
  h11==0.16.0 hf-xet==1.8.2 httpcore2==2.18.4 httpx2==2.18.4 \
  huggingface_hub==2.9.0 idna==3.22 numpy==2.6.0 onnxruntime==1.32.0 \
  packaging==26.4 protobuf==7.37.1 PyYAML==6.0.5 tokenizers==0.23.3 \
  tqdm==4.70.2 truststore==0.10.5 typing_extensions==4.16.0
COPY listen.py /app/listen.py
USER 10002:10002
ENV HOME=/tmp
ENTRYPOINT ["python", "-I", "-B", "/app/listen.py"]
