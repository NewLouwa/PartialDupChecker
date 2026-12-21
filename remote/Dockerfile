FROM nvidia/cuda:12.8.0-base-ubuntu24.04 AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential ca-certificates curl nasm pkg-config xz-utils zlib1g-dev
WORKDIR /build
RUN curl -fsSL --retry 3 https://codeload.github.com/FFmpeg/nv-codec-headers/tar.gz/refs/tags/n13.0.19.0 -o nv.tar.gz && \
    echo '86d15d1a7c0ac73a0eafdfc57bebfeba7da8264595bf531cf4d8db1c22940116  nv.tar.gz' | sha256sum -c - && \
    tar -xf nv.tar.gz && make -C nv-codec-headers-n13.0.19.0 install PREFIX=/usr
RUN curl -fsSL --retry 3 https://ffmpeg.org/releases/ffmpeg-8.0.1.tar.xz -o src.tar.xz && \
    echo '05ee0b03119b45c0bdb4df654b96802e909e0a752f72e4fe3794f487229e5a41  src.tar.xz' | sha256sum -c - && \
    tar -xf src.tar.xz && cd ffmpeg-8.0.1 && \
    ./configure --disable-autodetect --enable-zlib --disable-network --disable-doc --disable-debug --disable-everything \
    --enable-ffmpeg --enable-ffprobe --enable-ffnvcodec --enable-cuda --enable-nvdec \
    --enable-hwaccel=h264_nvdec,hevc_nvdec --enable-decoder=h264,hevc --enable-parser=h264,hevc \
    --enable-demuxer=mov,matroska,avi,mpegts,mpeg,asf,flv --enable-protocol=file,pipe \
    --enable-filter=fps,scale,format,hwdownload,transpose,hflip,vflip,rotate,trim,null \
    --enable-encoder=rawvideo --enable-muxer=rawvideo && \
    nice -n 15 make -j5 ffmpeg ffprobe
FROM nvidia/cuda:12.8.0-base-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 NVIDIA_DRIVER_CAPABILITIES=compute,utility,video
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-numpy ca-certificates zlib1g && rm -rf /var/lib/apt/lists/*
COPY --from=build /build/ffmpeg-8.0.1/ffmpeg /build/ffmpeg-8.0.1/ffprobe /usr/bin/
RUN ffmpeg -hide_banner -hwaccels | grep -qw cuda
WORKDIR /app
COPY partialdup.py pdc_remote.py remote/worker.py ./
USER 65534:65534
ENTRYPOINT ["python3","-u","worker.py"]
