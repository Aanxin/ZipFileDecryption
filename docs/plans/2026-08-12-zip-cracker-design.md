# 压缩包密码暴力破解 Web 应用 — 设计文档

- 日期：2026-08-12
- 状态：已确认
- 部署目标：Docker

## 1. 目标与范围

构建一个运行在 Docker 中的 Web 应用，对带密码保护的压缩包执行暴力破解，**成功后仅在 Web 端显示密码，不解压**。

### 支持的压缩格式
- ZIP（zipfile 标准库）
- RAR（rarfile + 系统 unrar）
- 7z（py7zr）
- ~~TAR.GZ~~（不支持下密码保护，已移除）

### 支持的破解策略
- 纯暴力枚举（字符集 + 长度范围）
- 字典攻击（上传或选已有字典文件）
- 掩码攻击（hashcat 风格占位符）

### 并行方案
**方案 B：单 Celery 任务 + 内部 multiprocessing.Pool**。
- Celery 负责"后台异步执行 + 状态/进度上报"
- task 内用 `multiprocessing.Pool(processes=用户设定线程数)` 做 CPU 并行
- 线程数由用户在设置页选择
- 选 B 而非 A（Celery 分片）：Docker 单容器=单机场景，跨机分布优势用不上；multiprocessing 与"设置页选线程数"映射自然，进度/取消统计统一简单

## 2. 架构与技术栈

### 容器编排（3 服务）
- `redis:7-alpine` — Celery broker + 任务状态 + 取消信号
- `web` — Flask + Gunicorn，提供 UI + JSON API
- `worker` — Celery worker（concurrency=1，内部 multiprocessing 已并行）

### 数据流
```
浏览器 → Flask(上传/提交) → SQLite(建 Job) → Celery.delay(job_id) → Redis 队列
                                                                        ↓
worker 取任务 → core/runner 启动 Pool → 多进程尝试密码 → Redis(进度/取消信号)
                          ↓ 找到密码
            Celery 任务成功返回 → SQLite(更新 status=success, password)
                          ↓
浏览器 轮询 /api/jobs/<id> → 拿到密码 → 页面显示（不解压）
```

### 依赖
```
flask==3.0.0
celery==5.3.6
redis==5.0.1
flask-sqlalchemy==3.1.1
rarfile==4.1
py7zr==0.20.8
gunicorn==21.2.0
```
系统包：`unrar`（RAR 支持）

## 3. 目录结构

```
cracker/
├── app/                      # Flask 层
│   ├── __init__.py           # create_app
│   ├── config.py
│   ├── models.py             # Job, Setting (SQLAlchemy)
│   ├── routes/
│   │   ├── main.py           # 首页/上传
│   │   ├── jobs.py           # 任务列表/详情/启动/取消/重试
│   │   ├── api.py            # 进度轮询 JSON
│   │   └── settings.py       # 设置页
│   ├── templates/            # Jinja2
│   └── static/
├── core/                     # 破解核心（无 Flask 依赖，便于测试）
│   ├── __init__.py
│   ├── archive.py            # 格式检测 + 统一密码尝试接口
│   ├── strategies/
│   │   ├── base.py           # PasswordGenerator 基类
│   │   ├── brute.py          # 暴力枚举(itertools.product)
│   │   ├── dictionary.py     # 字典逐行
│   │   └── mask.py           # 掩码解析与枚举
│   ├── runner.py             # multiprocessing.Pool 调度+进度+取消
│   └── tasks.py              # Celery task 定义
├── uploads/                  # 卷：上传文件
├── data/                     # 卷：sqlite + 字典文件
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

## 4. 数据模型（SQLite + SQLAlchemy）

### Job 表
| 字段 | 类型 | 说明 |
|---|---|---|
| id | int PK | |
| filename | str | 上传文件名 |
| file_path | str | 服务器存储路径 |
| format | str | zip/rar/7z（自动检测） |
| strategy | str | brute/dictionary/mask |
| params | JSON | 策略参数 |
| workers | int | 使用的进程数 |
| status | str | pending/running/success/failed/cancelled |
| password | str nullable | 找到的密码（成功后填） |
| tried | int | 已尝试数 |
| total | int nullable | 总数（暴力/掩码可算，字典=行数） |
| error | str nullable | 失败原因 |
| created_at / finished_at | datetime | |

### Setting 表（key-value）
`default_workers`、`default_charset`、`default_min_len`、`default_max_len`、`max_file_size`

### 策略参数 params 结构
- brute: `{"charset": "abc...012", "min_len": 1, "max_len": 6}`
- dictionary: `{"dict_path": "/data/dicts/rockyou.txt"}`
- mask: `{"mask": "pass?d?d"}`

## 5. UI 流程

1. **首页 `/`**：上传压缩包 → 自动检测格式 → 选策略 → 填参数 → 设线程数 → 提交
2. **任务列表 `/jobs`**：卡片展示状态/进度条/找到的密码
3. **任务详情 `/jobs/<id>`**：每秒轮询 `/api/jobs/<id>`，成功醒目显示密码 + 复制按钮（不解压），失败显示错误，可取消/重试
4. **设置页 `/settings`**：默认线程数、默认字符集、默认长度范围、最大上传大小

## 6. 破解核心算法

### 6.1 格式检测（magic bytes）
- ZIP: `50 4B 03 04`
- RAR: `52 61 72 21 1A 07`
- 7z:  `37 7A BC AF 27 1C`

### 6.2 统一密码尝试接口
```python
def try_password(file_path: str, fmt: str, password: str) -> bool
```
- zip: `zipfile.ZipFile` + `setpassword` + 读取首个加密条目
- rar: `rarfile.RarFile` + `setpassword` + `testrar()`
- 7z: `py7zr.SevenZipFile(password=...)` + `testzip()`
- 捕获各类异常 → 密码错误返回 False

### 6.3 密码生成器（统一接口：可迭代 + `total() -> int|None`）
- **BruteForceGenerator(charset, min_len, max_len)**：`itertools.product` 逐长度生成；total = Σ len(charset)^L
- **DictionaryGenerator(path)**：逐行 yield，去重去换行；total = 行数
- **MaskGenerator(mask)**：解析占位符为字符集列表，笛卡尔积

### 6.4 掩码语法
| 占位符 | 含义 |
|---|---|
| `?l` | a-z |
| `?u` | A-Z |
| `?d` | 0-9 |
| `?s` | 特殊符号 |
| `?a` | a-zA-Z0-9 |
| 其他字符 | 字面量 |

例：`pass?d?d` → pass00..pass99

### 6.5 runner 多进程调度（`core/runner.py`）
- 主进程：将生成器按 1000/批切片
- `multiprocessing.Pool(processes=workers, context='spawn')` + 共享 `Event` 停止信号
- `pool.imap_unordered(_try_batch, batches)` 遍历，每批返回 `{tried:[...], found:pw|None}`
- 主进程：累计 tried → 上报 Celery `PROGRESS` 状态；每批前检查 Redis `cancel:{job_id}` → 置 Event 终止 worker
- 找到密码或取消或耗尽 → `pool.terminate()` → 返回结果

worker 函数 `_try_batch(passwords)`：检查 stop_event → 逐个 try_password → 返回 `{tried, found}`

## 7. 进度与取消

- worker 每批后向 Celery 上报 `PROGRESS` state（tried/total）
- 前端每秒轮询 `/api/jobs/<id>` 获取进度
- 取消 API `/jobs/<id>/cancel` 往 Redis 写 `cancel:{job_id}=1`
- worker 主进程每批前检查该 key，存在则终止 Pool、置 status=cancelled

## 8. Docker 部署

### Dockerfile（基础 `python:3.11-slim`）
- 安装系统包：`unrar`
- pip install requirements
- 复制源码

### docker-compose.yml
- `redis:7-alpine`
- `web`：`gunicorn -b 0.0.0.0:5000 'app:create_app()'`，挂载 uploads/data 卷，端口 5000
- `worker`：`celery -A core.tasks worker --loglevel=info --concurrency=1`，挂载同卷
- 共享卷：`uploads`、`data`

## 9. 约束与非目标

- 成功后**不自动解压**，仅显示密码
- 单机单容器部署，不做跨机分布式
- 不支持 tar.gz（无密码保护机制）
- 无用户认证（容器内工具，假定可信网络）
