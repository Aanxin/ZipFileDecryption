# 基础镜像：python:3.11-slim（精简 Debian，体积小）
FROM python:3.11-slim

# 安装系统包：unrar（rarfile 解 RAR 必需的二进制）
# python:3.11-slim 基于 Debian Trixie，unrar 位于 non-free 组件（默认仅 main），
# 需先在 deb822 源文件（debian.sources）追加 non-free / non-free-firmware 组件。
# --no-install-recommends 避免拉入额外推荐包；安装后清理 apt 缓存减小镜像体积
RUN sed -i 's/Components: main/Components: main non-free non-free-firmware/g' \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends unrar \
    && rm -rf /var/lib/apt/lists/*

# 设置工作目录
WORKDIR /app

# 先单独 COPY requirements.txt 并安装依赖，利用 Docker 层缓存
# requirements 变化时才重装，源码改动不触发 pip install
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制项目源码
COPY . .

# 创建运行时目录：uploads 存上传的压缩包，data 存 SQLite 数据库
RUN mkdir -p uploads data

# 暴露 Flask/gunicorn 端口
EXPOSE 5000

# 默认启动 web 服务（重构后单容器：含破解后台线程，无独立 worker）
CMD ["gunicorn", "-b", "0.0.0.0:5000", "app.wsgi:app"]
