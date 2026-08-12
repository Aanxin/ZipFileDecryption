# 去除 Redis/Celery 依赖 — 实现计划

- 日期：2026-08-12
- 关联设计：[2026-08-12-remove-redis-celery-design.md](./2026-08-12-remove-redis-celery-design.md)
- 执行方式：TDD（每个任务：写测试 → 看失败 → 实现 → 看通过 → 提交）

## 任务依赖图

```
R1 config/__init__ 清理 ── R2 models 加 cancelled ── R3 tasks 函数化
                                                        ├─ R4 routes/jobs 改造
                                                        └─ R5 routes/api 删 AsyncResult
R6 启动清理（__init__）─┘
R7 删 celery_worker + requirements + Dockerfile + docker-compose ── R8 测试清理
                                                                       └─ R9 端到端验证
```

约定：
- 每个任务结束后运行 `python -m pytest tests/ -v` 全量回归
- TDD 顺序：先改/写测试看红 → 改实现看绿 → 必要时重构

---

## R1 — config 与 __init__ 清理 Redis/Celery 引用

**文件**：`app/config.py`、`app/__init__.py`

**实现要点**
- `app/config.py`：删 `_redis_url` 函数、`REDIS_URL` / `CELERY_BROKER_URL` / `CELERY_RESULT_BACKEND` 三个配置项
- `app/__init__.py`：
  - 删 `from celery import Celery`
  - 删模块级 `celery = Celery("cracker")`
  - 删 `celery.conf.update(...)`
  - 删 `ContextTask` 类与 `celery.Task = ContextTask`
  - 删 `if app.config.get("TESTING", False)` 下的 `result_backend="cache+memory://"` 与 `task_eager_propagates` 分支（保留 `task_always_eager` 引用相关清理）

**验证**：`python -c "from app import create_app; create_app()"` 不报错；`python -c "from app import config; assert not hasattr(config.Config, 'REDIS_URL')"` 不报错

---

## R2 — Job 模型新增 cancelled 列

**文件**：`app/models.py`、`tests/test_models.py`

**测试**（先写）
- `test_job_default_cancelled_is_false`：新建 Job 不指定 cancelled，默认 False
- `test_job_cancelled_can_be_set_true`：赋值 True 后 commit，重新查询得到 True

**实现**
- `Job` 新增 `cancelled = db.Column(db.Boolean, nullable=False, default=False)`
- 注释更新：`status="cancelled"` 由 runner 检测到 `cancelled=True` 后写入

**验证**：新增 2 个测试通过

---

## R3 — tasks.py 函数化 + submit_crack_job

**文件**：`app/tasks.py`、`tests/test_tasks.py`

**测试改造**（先写看红）
- 现有 `test_crack_job_success` / `not_found` / `cancelled` / `progress_reported` / `unknown_strategy` 5 个用例：
  - 调用方式从 `crack_job.delay(job_id)` 或 `crack_job.apply_async(...)` 改为 `crack_job(job_id)` 直接调用
  - 签名从 `crack_job(self, job_id)` → `crack_job(job_id)`
  - `_is_cancelled` 的 monkeypatch 路径不变（仍是 `app.tasks._is_cancelled`），但实现改成查 db（测试通过 monkeypatch 跳过真实 db 读取）
- 新增 `test_submit_crack_job_in_testing_runs_synchronously`：
  - TESTING=True 时调 `submit_crack_job(job_id)` 同步执行 crack_job 并改 Job.status
- 新增 `test_submit_crack_job_in_prod_starts_thread`：
  - 用 monkeypatch 把 `threading.Thread` 替换为记录 target 的假对象，验证 TESTING=False 时启动线程且 target 是 crack_job 调用

**实现**
- 删 `@celery.task(bind=True, ignore_result=True)` 装饰器
- `crack_job(self, job_id)` → `crack_job(job_id)`，删函数体内所有 `self.` 引用（`self.update_state` 删掉）
- `_is_cancelled(job_id)`：从 Redis 查 → `db.session.get(Job, int(job_id)).cancelled`
- 新增 `submit_crack_job(job_id)`：
  ```python
  from flask import current_app
  import threading

  def submit_crack_job(job_id):
      if current_app.config.get("TESTING"):
          crack_job(job_id)
      else:
          def _runner():
              with current_app.app_context():
                  crack_job(job_id)
          threading.Thread(target=_runner, daemon=True).start()
  ```

**验证**：5 个旧测试 + 2 个新测试通过

---

## R4 — routes/jobs.py 改用 submit_crack_job + db 取消

**文件**：`app/routes/jobs.py`、`tests/test_route_jobs.py`

**测试改造**（先写看红）
- `_FakeCrackTask` → 替换为 `_FakeSubmitter`：记录 `submit_calls = [job_id_int]`
- `monkeypatch.setattr("app.routes.jobs.crack_job", fake)` → `monkeypatch.setattr("app.routes.jobs.submit_crack_job", fake.submit)`
- `test_start_job_calls_crack_job_delay` → `test_start_job_calls_submit_crack_job`：断言 `fake.submit_calls == [job.id]`（int，不再是 str）
- 新增 `test_cancel_job_sets_db_cancelled_true`：
  - 造一个 pending Job，POST /jobs/<id>/cancel，断言 db.Job.cancelled == True
- 删除原 `test_cancel_job_calls_set_cancel`（已被 db 取消测试替代）

**实现**
- 删 `_set_cancel` 函数
- `start_job`：`crack_job.apply_async(...)` → `submit_crack_job(job_id)`（job_id 是 int）
- `cancel_job`：`_set_cancel(job_id)` → `job.cancelled = True; db.session.commit()`
- import 从 `from app.tasks import crack_job` → `from app.tasks import submit_crack_job`

**验证**：所有 test_route_jobs 用例通过

---

## R5 — routes/api.py 删 AsyncResult 合并

**文件**：`app/routes/api.py`、`tests/test_route_api.py`

**测试改造**（先写看红）
- 删 `test_progress_merge_prefers_celery_realtime` 用例（已不适用）
- 其他用例（not_found / pending / success / failed）保持不变，断言字段不变

**实现**
- 删 `from app.tasks import crack_job`
- 删 `_FINAL_STATES` 常量（不再需要）
- 删函数体内 try/except AsyncResult 分支
- 直接用 `job.status` / `job.tried` / `job.total` 等返回 JSON

**验证**：test_route_api 全部通过

---

## R6 — create_app 启动清理僵尸 running

**文件**：`app/__init__.py`、`tests/test_app_skeleton.py`

**测试**（先写）
- `test_startup_marks_stale_running_jobs_as_failed`：
  - 在 db 造一个 `status="running"` 的 Job
  - 重新调 `create_app()`（用相同 db 文件）
  - 断言该 Job `status="failed"` 且 `error="进程重启中断"` 且 `finished_at` 非空

**实现**
- `create_app()` 在 `db.create_all()` 之后插入：
  ```python
  from app.models import Job
  from datetime import datetime
  stale = Job.query.filter_by(status="running").all()
  for j in stale:
      j.status = "failed"
      j.error = "进程重启中断"
      j.finished_at = datetime.utcnow()
  db.session.commit()
  ```

**验证**：新增测试通过；现有 test_app_skeleton 4 个测试仍通过

---

## R7 — 删除 celery_worker + requirements + Dockerfile + docker-compose

**文件**：`app/celery_worker.py`、`requirements.txt`、`Dockerfile`、`docker-compose.yml`

**实现**
- 删除 `app/celery_worker.py` 文件
- `requirements.txt`：删 `celery==5.3.6`、`redis==5.0.1` 两行
- `Dockerfile`：更新注释（删「compose 会为 worker 覆盖 command」），CMD 保持
- `docker-compose.yml`：
  - 删 `redis` 服务块
  - 删 `worker` 服务块
  - 删 `web.depends_on`
  - 删 redis 相关 environment
  - `web.command` 改为 `gunicorn -b 0.0.0.0:5000 --workers 1 --threads 8 --timeout 120 --access-logfile - app.wsgi:app`
  - 更新顶部注释（从「三服务」改为「单服务」）

**验证**：
- `docker compose config` 无错误
- `docker compose build` 成功
- 容器内 `python -c "import celery"` 抛 ImportError（依赖已移除）

---

## R8 — conftest 与回归测试

**文件**：`tests/conftest.py`、`tests/test_route_jobs.py`（残留清理）

**实现**
- `tests/conftest.py`：确认无 celery 配置残留（原本就靠 TESTING 分支，R1 已清）
- 全局搜索 `celery` / `redis` / `Celery` / `REDIS` / `apply_async` / `AsyncResult` / `crack_job.delay` 字符串：
  - `Grep` 全部 .py 文件应无匹配（除文档）
- 跑 `python -m pytest tests/ -v` 全绿

**验证**：102 个测试（减去删掉的 1-2 个，加新增的 3-4 个）全过

---

## R9 — 端到端 Docker 验证

**操作**
1. `docker compose down`（清掉旧三服务）
2. `docker compose up --build -d`
3. `docker compose ps`：确认只有 1 个 web 容器
4. `docker compose exec web python -c "import celery"` 应抛 ImportError
5. 浏览器访问 http://localhost:5000
6. 上传一个密码为 "abc" 的 AES zip（charset=abc, min=3, max=3, workers=2）
7. 启动 → 轮询 /api/jobs/<id> 进度增长 → status=success + password=abc
8. 启动另一个长任务 → 点取消 → 数秒后 status=cancelled
9. `docker compose restart web` → 之前 running 的 Job → failed + error="进程重启中断"

**验证**：1-9 全部符合预期

---

## 任务验收清单

- [ ] R1 config/init 清理
- [ ] R2 Job.cancelled 列
- [ ] R3 crack_job 函数化 + submit_crack_job
- [ ] R4 routes/jobs 改造
- [ ] R5 routes/api 删 AsyncResult
- [ ] R6 启动清理僵尸 running
- [ ] R7 删 celery_worker + 依赖 + Docker 配置
- [ ] R8 全量测试通过 + grep 无残留
- [ ] R9 Docker 端到端验证通过
