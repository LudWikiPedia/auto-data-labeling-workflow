# 只装「环境」的最小镜像：Python + 两个依赖。
#
# 基础镜像刻意用本地已有的 python:3.11-alpine：
#   本机 docker build 拉不到 docker.io（DNS 污染），但容器内的网络是正常的，
#   所以「Base 用本地镜像 + RUN 里装依赖」这条路能走通。
#   换机器时如果 docker.io 正常，可以改回 python:3.11-slim。
FROM python:3.11-alpine

ENV PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 先装依赖再拷代码，命中层缓存：改业务代码不会触发重新装包
COPY requirements.txt ./
RUN pip install --no-cache-dir requests cryptography \
    && (pip install --no-cache-dir python-snappy \
        || echo "python-snappy 跳过：只有读取浏览器本地存储时才需要它")

# 再复制脚本：只放运行必需的 9 个文件。
# 分析/摸底类脚本（probe_*、analyze*、crawl_chunks 等）不进镜像，避免把分析过程也发出去。
COPY ontime.py inventory.py inventory_stats.py count_packets.py \
     pack_for_xtreme1.py xtreme1_import.py verify_import.py go.py panel.py ./
COPY requirements.txt ./

EXPOSE 18091
CMD ["python", "panel.py"]
