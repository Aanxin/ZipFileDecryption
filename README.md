# ZipFileDecryption

压缩包密码暴力破解 Web 应用 —— 单容器 Docker 部署，支持 ZIP / RAR / 7z 三种格式，提供暴力枚举、字典攻击、掩码攻击三种策略，内置线程池并行、中断继续、速率限制等能力。

## 特性

- **三种压缩格式**：ZIP（含 AES 加密）、RAR（RAR3/RAR5）、7z
- **三种破解策略**：
  - 暴力枚举（`brute`）：自定义字符集与长度区间，按字典序逐长度生成
  - 字典攻击（`dictionary`）：逐行读取字典文件，去重去空行惰性产出
  - 掩码攻击（`mask`）：hashcat 风格占位符 `?l ?u ?d ?s ?a ??` 笛卡尔积
- **线程池并行**：基于 `ThreadPoolExecutor`，解压操作释放 GIL，多线程获得真实加速
- **中断继续**：进程重启后 `running` 任务自动标记为 `interrupted`，用户可点击「继续」从上次 `tried` 处续跑
- **速率限制**：令牌桶算法控制每秒最大尝试数，降低 CPU 占用
- **Web 进度轮询**：详情页每秒拉取 `/api/jobs/<id>`，实时显示进度条、状态、密码
- **单容器部署**：去除 Redis / Celery 依赖，破解任务在 Flask 进程内以 daemon 线程执行

## 快速开始

### 环境要求

- Docker + Docker Compose

### 部署

```bash
git clone https://github.com/Aanxin/ZipFileDecryption.git
cd ZipFileDecryption
docker compose up --build
```

访问 http://localhost:5000

### 本地开发

```bash
pip install -r requirements.txt
# 确保系统已安装 unrar（RAR 格式必需）
gunicorn -b 0.0.0.0:5000 'app.wsgi:app'
# 或开发模式
flask --app app.wsgi:app run --debug
```

## 使用指南

### 提交任务

1. 打开首页，上传压缩包（zip / rar / 7z）
2. 选择破解策略并填写参数
3. 提交后跳转到任务详情页，自动开始破解

### 任务状态

| 状态 | 含义 |
|------|------|
| `pending` | 已创建，等待启动 |
| `running` | 正在破解 |
| `success` | 成功找到密码 |
| `failed` | 失败（详见错误信息） |
| `cancelled` | 用户取消 |
| `interrupted` | 进程重启打断，可点击「继续」恢复 |

### 掩码语法

| 占位符 | 含义 | 字符集 |
|--------|------|--------|
| `?l` | 小写字母 | a-z |
| `?u` | 大写字母 | A-Z |
| `?d` | 数字 | 0-9 |
| `?s` | 特殊符号 | !@#$%^&*()-_=+[]{}\|;:,.<>?/ |
| `?a` | 字母数字 | a-z + A-Z + 0-9 |
| `??` | 转义 | 字面 `?` |
| 其他 | 字面量 | 该字符本身 |

示例：`pass?d?d` 匹配 `pass00` 到 `pass99`

### 设置页

访问 `/settings` 配置：

- `default_workers`：默认线程数
- `default_charset`：默认字符集
- `default_min_len` / `default_max_len`：默认长度区间
- `max_file_size`：上传大小上限（字节）
- `rate_limit`：每秒最大尝试数（0 = 不限速）

## 项目结构

```
.
├── app/                    # Flask 应用
│   ├── __init__.py         # create_app 工厂
│   ├── config.py           # 配置类
│   ├── models.py           # Job / Setting 数据模型
│   ├── tasks.py            # crack_job 后台任务（daemon 线程）
│   ├── wsgi.py             # WSGI 入口（注册蓝图）
│   ├── routes/             # 路由蓝图
│   │   ├── main.py         # 首页与上传
│   │   ├── jobs.py         # 任务列表/详情/启动/取消/重试
│   │   ├── api.py          # JSON 进度查询
│   │   └── settings.py     # 设置页
│   ├── templates/          # Jinja2 模板
│   └── static/style.css    # 样式
├── core/                   # 破解核心（无 Web 依赖）
│   ├── archive.py          # 格式检测 + 密码验证
│   ├── runner.py           # 多线程调度 + 限速器
│   └── strategies/         # 密码生成器
│       ├── base.py         # 抽象基类（含 skip 续跑）
│       ├── brute.py        # 暴力枚举
│       ├── dictionary.py   # 字典攻击
│       └── mask.py         # 掩码攻击
├── tests/                  # 测试（138 个）
├── uploads/                # 上传文件存储（运行时）
├── data/                   # SQLite 数据库存储（运行时）
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## 测试

```bash
pip install -r requirements.txt
python -m pytest -q
```

## 技术栈

- **Web**：Flask 3.0 + Gunicorn 21
- **ORM**：Flask-SQLAlchemy 3.1 + SQLite
- **压缩库**：pyzipper（AES zip）、rarfile（RAR，依赖系统 unrar）、py7zr（7z）
- **并行**：concurrent.futures.ThreadPoolExecutor
- **容器**：python:3.11-slim + Debian Trixie non-free（unrar）

## 注意事项

- **RAR 格式**：依赖系统 `unrar` 命令（非 `unrar-free`），Dockerfile 已配置 Debian Trixie 的 `non-free` 源
- **SQLite 路径**：必须使用绝对路径 `sqlite:////app/data/cracker.db`，否则 Flask-SQLAlchemy 3.x 会相对到 `instance_path`
- **Gunicorn 配置**：`--workers 1 --threads 8 --timeout 120`，单 worker 避免多进程写 SQLite，120s 超时避免长轮询被杀
- **密码长度上限**：`Job.total` 使用 `BigInteger`（最大 2⁶³-1），但 50²⁰ ≈ 9.5×10³³ 仍超出，纯 CPU 暴力对 ≥10 位混合字符密码无实用价值，建议改用字典或掩码

## License

MIT
