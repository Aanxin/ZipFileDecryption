# 去除 Redis/Celery 依赖 — 设计文档

- 日期：2026-08-12
- 状态：已确认
- 关联文档：[2026-08-12-zip-cracker-design.md](./2026-08-12-zip-cracker-design.md)（原设计，本设计为其重构）
- 目标：让项目在单个 Docker 容器内独立运行，无需 Redis/Celery

## 1. 背景与动机

原设计（见关联文档 §2）使用三服务编排：`redis` + `web` + `worker`。Redis 在其中承担三个角色：

1. **Celery broker**：web 通过 `apply_async` 把任务投递到 Redis 队列，worker 拉取执行
2. **取消信号存储**：cancel 路由写 `cancel:{job_id}`，crack_job 轮询该键
3. **进度实时查询**：api 路由用 `AsyncResult.info` 读 Celery 实时上报的 PROGRESS meta

用户要求去掉这些外部依赖，使 `docker run` 单个镜像即可运行。

### 重构原则
- **不引入新依赖**：不替换为 RQ / Huey / Django-Q 等，避免搬运负担
- **复用现有代码**：`core/runner.py` 的 `ThreadPoolExecutor` 破解逻辑保持不变
- **保留对外接口**：路由 URL、模板、JSON API 字段不变，前端无需改动

## 2. 架构

### 2.1 单容器架构
```
┌─────────────────────────────────────────┐
│  Docker 容器（python:3.11-slim）         │
│                                          │
│  gunicorn --workers 1 --threads 8        │
│      ↓                                   │
│  Flask (sync worker)                     │
│      ├─ /jobs/<id>/start                 │
│      │     └─ threading.Thread(daemon)   │
│      │           └─ crack_job(job_id)    │
│      │                 └─ core/runner    │
│      │                       └─ ThreadPool│
│      ├─ /jobs/<id>/cancel → Job.cancelled │
│      └─ /api/jobs/<id>    → 读 db.Job     │
│                                          │
│  SQLite (/app/data/cracker.db)            │
└─────────────────────────────────────────┘
```

### 2.2 数据流
```
浏览器 POST /jobs/<id>/start
   ↓
Flask 路由：Job.status=pending → threading.Thread(crack_job, daemon=True).start()
   ↓
后台线程：app.app_context().push()
   ↓
crack_job：Job.status=running → core/runner.run(...)
   ↓
   ├─ progress_cb(tried, total)：写 Job.tried + commit
   └─ cancel_check()：读 Job.cancelled，True 则置 stop_event
   ↓
完成：Job.status = success/failed/cancelled + password/error + finished_at
   ↓
浏览器轮询 GET /api/jobs/<id> → 直接读 db.Job 返回 JSON
```

### 2.3 为何选「进程内后台线程 + DB 取消标志」
- **简单**：无新依赖、无新进程、无跨进程通信
- **稳定**：SQLite WAL 模式 + 单写线程（gunicorn 1 worker）+ 多读线程（api 轮询），无并发冲突
- **复用**：`core/runner.py` 内部已是 ThreadPoolExecutor，再加一层线程做宿主无额外开销
- **风险可控**：见 §5 风险与缓解

## 3. 详细设计

### 3.1 `app/tasks.py`：crack_job 普通函数化
- 删除 `@celery.task` 装饰器、`bind=True`、`self` 参数、`self.update_state`
- 保留 `_make_generator(job)` 与 `_is_cancelled(job_id)` 函数
- `_is_cancelled` 改为查 db：`db.session.get(Job, job_id).cancelled`（替换原 Redis 查询）
- `crack_job(job_id)` 签名从 `crack_job(self, job_id)` → `crack_job(job_id)`
- 进度回调 `progress_cb` 仅写 `Job.tried`（删 `self.update_state`）
- 新增 `submit_crack_job(job_id)`：
  ```python
  def submit_crack_job(job_id):
      """生产：起 daemon 线程；TESTING：同步执行。"""
      if current_app.config.get("TESTING"):
          crack_job(job_id)
      else:
          def _runner():
              with current_app.app_context():
                  crack_job(job_id)
          threading.Thread(target=_runner, daemon=True).start()
  ```

### 3.2 `app/routes/jobs.py`：路由调整
- `start_job`：`crack_job.apply_async(args=[str(job_id)], ignore_result=True)` → `submit_crack_job(job_id)`（job_id 传 int）
- `cancel_job`：删 `_set_cancel`，改为 `job.cancelled = True; db.session.commit()`
- 测试 monkeypatch 点从 `crack_job`（Celery task）→ `submit_crack_job`（函数）

### 3.3 `app/routes/api.py`：删 Celery 合并
- 删 `from app.tasks import crack_job`
- 删 `crack_job.AsyncResult(str(job_id))` 与 state/info 合并分支
- 直接返回 `db.Job` 字段（`status`/`tried`/`total`/`password`/`error`/`strategy`/`filename`）

### 3.4 `app/models.py`：新增列
- `Job` 增 `cancelled = db.Column(db.Boolean, nullable=False, default=False)`
- 现有 `status="cancelled"` 语义保留：runner 检测到 `cancelled=True` 后将 status 写为 `cancelled`
- 列由 SQLAlchemy `db.create_all()` 自动建表；对**已存在的旧库**需手动迁移（本场景部署即重建，无存量数据，故不写迁移脚本）

### 3.5 `app/__init__.py`：清理 Celery 绑定
- 删 `from celery import Celery`、模块级 `celery = Celery("cracker")`
- 删 `celery.conf.update(...)`、`ContextTask` 类、`celery.Task = ContextTask`
- 删 `from app import tasks` 的 noqa 注释（仍需 import 触发函数定义）
- 新增启动清理：`db.create_all()` 后把 `Job.status == "running"` 的记录置为 `failed` + `error="进程重启中断"` + `finished_at=now`，防止上次崩溃残留的僵尸 running 状态

### 3.6 `app/config.py`：删 Redis 配置
- 删 `_redis_url`、`REDIS_URL`、`CELERY_BROKER_URL`、`CELERY_RESULT_BACKEND`

### 3.7 `app/celery_worker.py`：删除整个文件

### 3.8 `app/wsgi.py`：无需改动（仅 import create_app + 注册蓝图）

### 3.9 `requirements.txt`：删依赖
```
- celery==5.3.6
- redis==5.0.1
```

### 3.10 `Dockerfile`
- 保持 `python:3.11-slim` + unrar + gunicorn
- CMD 保持不变（docker-compose 覆盖）
- 注释更新：删除「worker 覆盖 command」相关说明

### 3.11 `docker-compose.yml`：单服务
- 删 `redis` 服务、`worker` 服务
- 删 healthcheck / depends_on
- `web` 的 `command` 改为 `gunicorn -b 0.0.0.0:5000 --workers 1 --threads 8 --timeout 120 --access-logfile - app.wsgi:app`
- 删 redis 相关 environment
- volumes 保持 `./uploads` + `./data`（仍需持久化上传与 SQLite）

### 3.12 测试改造
- `tests/conftest.py`：删 celery eager 配置（原 conftest 未显式配 celery，但 `create_app` 内 `TESTING` 分支删掉即可）
- `tests/test_route_jobs.py`：
  - `_FakeCrackTask` 替换为 `submit_crack_job` 的 mock（记录 job_id 调用）
  - monkeypatch 点：`app.routes.jobs.submit_crack_job`
- `tests/test_route_api.py`：删 AsyncResult fixture、删 PROGRESS 合并测试用例
- `tests/test_tasks.py`：`crack_job(job_id)` 直接调用（已无 self）；保留成功/失败/取消/进度/未知策略 5 个用例

## 4. 影响范围

### 4.1 文件变更清单
| 文件 | 操作 |
|---|---|
| `app/__init__.py` | 删 Celery，加启动清理 |
| `app/config.py` | 删 Redis 配置 |
| `app/celery_worker.py` | 删除 |
| `app/tasks.py` | crack_job 去装饰器，新增 submit_crack_job |
| `app/routes/jobs.py` | apply_async → submit_crack_job，cancel 走 db |
| `app/routes/api.py` | 删 AsyncResult 合并 |
| `app/models.py` | Job 加 cancelled 列 |
| `requirements.txt` | 删 celery、redis |
| `docker-compose.yml` | 单服务化 |
| `Dockerfile` | 注释更新 |
| `tests/conftest.py` | 清理 |
| `tests/test_route_jobs.py` | mock 改造 |
| `tests/test_route_api.py` | 删 Celery 相关用例 |
| `tests/test_tasks.py` | 适配新签名 |

### 4.2 不变的部分
- `core/` 全部（archive、runner、strategies）
- `app/routes/main.py`、`app/routes/settings.py`
- `app/models.py` 的 Setting 模型
- 模板与静态资源
- API JSON 字段（status/tried/total/password/error/strategy/filename）
- 路由 URL

## 5. 风险与缓解

| 风险 | 缓解 |
|---|---|
| gunicorn 重启丢失 daemon 线程 | 启动清理把残留 running 置为 failed；用户重试即可 |
| daemon 线程异常未捕获导致静默失败 | crack_job 内 try/except 兜底写 `Job.status=failed + error` |
| SQLite 单写入连接竞争 | 仅后台 1 个写线程 + WAL 模式；api 是只读 |
| 单 worker 无法水平扩展 | YAGNI；用户单机场景不需要 |
| gunicorn sync worker 被后台线程阻塞 | start_job 只做 `Thread.start()`（非阻塞），HTTP 请求瞬间返回 |

## 6. 验收标准
1. `docker compose up --build` 后只有 1 个容器运行
2. 上传 zip → 启动 → 进度实时增长 → 找到密码后页面显示
3. 中途点取消 → 任务在数秒内变为 cancelled
4. 重启容器 → 之前 running 的 Job 自动变为 failed
5. 全部单元测试通过
6. 无任何对 redis / celery / Celery 符号的引用残留
