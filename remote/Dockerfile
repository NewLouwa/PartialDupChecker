FROM nvidia/cuda:12.8.0-base-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 NVIDIA_DRIVER_CAPABILITIES=compute,utility,video
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg python3 python3-numpy ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY partialdup.py pdc_remote.py remote/worker.py ./
USER 65534:65534
ENTRYPOINT ["python3","-u","worker.py"]
