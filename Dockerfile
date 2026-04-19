# Support custom base image
FROM agentkit-prod-public-cn-beijing.cr.volces.com/base/py-simple:python3.11-bookworm-slim-latest

ENV UV_SYSTEM_PYTHON=1 UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 DOCKER_CONTAINER=1 UV_HTTP_TIMEOUT=300

COPY requirements.txt requirements.txt

# 使用阿里云镜像加速，解决国内网络超时问题
RUN uv pip install --index-url https://mirrors.aliyun.com/pypi/simple/ \
    --trusted-host mirrors.aliyun.com \
    -r requirements.txt

EXPOSE 8000

WORKDIR /app

# Copy entire project
COPY . .

CMD ["python", "-m", "main"]
