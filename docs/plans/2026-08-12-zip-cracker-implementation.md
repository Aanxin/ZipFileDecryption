# 压缩包密码暴力破解 — 实现计划

- 日期：2026-08-12
- 关联设计：[2026-08-12-zip-cracker-design.md](./2026-08-12-zip-cracker-design.md)
- 执行方式：TDD（每个任务：写测试 → 看失败 → 实现 → 看通过 → 提交）

## 任务依赖图

```
T1 骨架
 ├─ T2 archive.detect_format
 ├─ T3 archive.try_password
 └─ T4 strategies/base
      ├─ T5 brute
      ├─ T6 dictionary
      └─ T7 mask
           └─ T8 runner（依赖 T2/T3/T4）
                └─ T9 tasks（Celery，依赖 T8）
T10 Flask app factory + config ── T11 models
                                   ├─ T12 routes/main（上传）
                                   ├─ T13 routes/jobs（列表/详情/启动/取消/重试）
                                   ├─ T14 routes/api（进度轮询）
                                   └─ T15 routes/settings
                                        └─ T16 模板与静态资源
T17 Dockerfile ── T18 docker-compose ── T19 端到端集成
```

---

## T1 — 项目骨架与依赖

**文件**：`requirements.txt`、`app/__init__.py`、`app/config.py`、`core/__init__.py`、`core/strategies/__init__.py`

**实现要点**
- 写 requirements.txt（见设计文档 §2）
- `app/config.py`：`Config` 类，含 `SECRET_KEY`、`SQLALCHEMY_DATABASE_URI=sqlite:///data/cracker.db`、`UPLOAD_FOLDER`、`REDIS_URL`、`CELERY_BROKER_URL`
- `app/__init__.py`：`create_app()` 工厂，初始化 SQLAlchemy、注册蓝图占位

**验证**：`python -c "from app import create_app; create_app()"` 不报错

---

## T2 — 格式检测（magic bytes）

**文件**：`core/archive.py`、`tests/test_archive_detect.py`

**测试**
- 给定 zip/rar/7z 各一个测试样本（放 `tests/fixtures/`），`detect_format(path)` 返回 `"zip"/"rar"/"7z"`
- 未知头 → 抛 `ValueError`

**实现**：读前 8 字节比对 magic（见设计 §6.1）

**验证**：`pytest tests/test_archive_detect.py -v`

---

## T3 — 统一密码尝试接口

**文件**：`core/archive.py`（追加）、`tests/test_archive_try_password.py`

**测试**（用 `pyzipper` 或 `zipfile` 在 fixture 里造带密码样本）
- 正确密码 → True
- 错误密码 → False
- zip/rar/7z 各一组

**实现**：`try_password(file_path, fmt, password) -> bool`（见设计 §6.2）

**验证**：`pytest tests/test_archive_try_password.py -v`

---

## T4 — 生成器基类

**文件**：`core/strategies/base.py`、`tests/test_strategies_base.py`

**测试**：`PasswordGenerator` 抽象基类要求子类实现 `__iter__` 与 `total()`

**实现**：定义抽象接口

**验证**：`pytest tests/test_strategies_base.py -v`

---

## T5 — 暴力枚举生成器

**文件**：`core/strategies/brute.py`、`tests/test_brute.py`

**测试**
- `BruteForceGenerator("ab", 1, 2)` 迭代产出 `a,b,aa,ab,ba,bb`
- `total()` == 6
- `min_len > max_len` 抛 ValueError

**实现**：`itertools.product` 逐长度（见设计 §6.3）

**验证**：`pytest tests/test_brute.py -v`

---

## T6 — 字典生成器

**文件**：`core/strategies/dictionary.py`、`tests/test_dictionary.py`

**测试**
- 临时字典文件含 `123\nabc\n123\n` → 产出 `123, abc`（去重）
- `total()` == 去重后行数
- 文件不存在抛 FileNotFoundError

**实现**：逐行读 + 集合去重

**验证**：`pytest tests/test_dictionary.py -v`

---

## T7 — 掩码生成器

**文件**：`core/strategies/mask.py`、`tests/test_mask.py`

**测试**
- `MaskGenerator("a?d")` → `a0..a9`（10 个）
- `MaskGenerator("?l?d")` → 26*10=260
- `total()` 正确
- 非法占位符 `?x` 抛 ValueError
- 转义：`??` → 字面 `?`

**实现**：解析掩码为 [(charset1), (charset2), ...]，`itertools.product` 笛卡尔积

**验证**：`pytest tests/test_mask.py -v`

---

## T8 — 多进程调度 runner

**文件**：`core/runner.py`、`tests/test_runner.py`

**测试**（用小字典/小暴力空间造已知密码的 zip）
- 给定已知密码 `"abc"` 的 zip + BruteForceGenerator("abc",3,3) → `run(...)` 返回 `"abc"`
- 找不到 → 返回 None
- `cancel_check` 在第 N 次返回 True → 提前终止，已 tried 数 < total
- 进度回调被调用，tried 单调递增

**实现**：`run(job_dict, progress_cb, cancel_check) -> str|None`（见设计 §6.5）
- `multiprocessing.get_context('spawn')`
- Pool + 共享 Event + imap_unordered
- 1000/批切片

**验证**：`pytest tests/test_runner.py -v`（注意 Windows spawn 限制，测试用小样本）

---

## T9 — Celery task 封装

**文件**：`core/tasks.py`、`tests/test_tasks.py`

**测试**（用 Celery eager 模式 `task_always_eager=True`）
- `crack_job.delay(job_id)` 执行后 Job.status 变 success、password 填入
- 找不到 → status=failed、error 填入
- 取消信号存在 → status=cancelled

**实现**：`@celery.task` 包装 runner，从 SQLite 读 Job、写回结果、上报 PROGRESS

**验证**：`pytest tests/test_tasks.py -v`

---

## T10 — Flask app factory 与 config

**文件**：`app/__init__.py`、`app/config.py`、`tests/test_app.py`

**测试**
- `create_app()` 返回 Flask app，`/health` 返回 200
- 配置项可被覆盖

**实现**：完整 create_app，注册所有蓝图、初始化 db、celery

**验证**：`pytest tests/test_app.py -v`

---

## T11 — 数据模型

**文件**：`app/models.py`、`tests/test_models.py`

**测试**
- 创建 Job（status=pending）能持久化并读回
- status 枚举校验
- Setting key-value 读写
- params JSON 字段存取

**实现**：`Job`、`Setting` SQLAlchemy 模型（见设计 §4）

**验证**：`pytest tests/test_models.py -v`

---

## T12 — 首页与上传

**文件**：`app/routes/main.py`、`tests/test_route_main.py`

**测试**
- `GET /` 返回 200 + 上传表单
- `POST /` 带文件 → 创建 Job、文件存 uploads/、重定向到 `/jobs/<id>`
- 大文件超限被拒
- 格式检测自动填 format 字段

**实现**：上传、保存、detect_format、建 Job、重定向

**验证**：`pytest tests/test_route_main.py -v`

---

## T13 — 任务列表/详情/启动/取消/重试

**文件**：`app/routes/jobs.py`、`tests/test_route_jobs.py`

**测试**
- `GET /jobs` 列出所有 Job
- `GET /jobs/<id>` 详情
- `POST /jobs/<id>/start` → `crack_job.delay(id)`、status=running
- `POST /jobs/<id>/cancel` → Redis 写 cancel 标志、status=cancelled（最终）
- `POST /jobs/<id>/retry` → 复制 Job 重新提交

**实现**：CRUD + 启动/取消/重试逻辑

**验证**：`pytest tests/test_route_jobs.py -v`

---

## T14 — 进度轮询 API

**文件**：`app/routes/api.py`、`tests/test_route_api.py`

**测试**
- `GET /api/jobs/<id>` 返回 JSON `{status, tried, total, password, error}`
- 找到密码后返回 password
- 任务不存在 → 404

**实现**：从 SQLite 读 Job + 从 Celery AsyncResult 取实时 PROGRESS 合并

**验证**：`pytest tests/test_route_api.py -v`

---

## T15 — 设置页

**文件**：`app/routes/settings.py`、`tests/test_route_settings.py`

**测试**
- `GET /settings` 显示当前默认值
- `POST /settings` 更新 Setting 表并重定向
- 非法值（如 workers<1 或 >64）被拒

**实现**：Setting 表读写

**验证**：`pytest tests/test_route_settings.py -v`

---

## T16 — 模板与静态资源

**文件**：`app/templates/*.html`、`app/static/*.{css,js}`

**实现**
- base.html 布局
- index.html 上传表单（策略选择动态显示对应参数表单）
- jobs.html 列表卡片 + 进度条
- job_detail.html 详情 + 轮询 JS + 复制按钮
- settings.html 设置表单
- 简洁 CSS

**验证**：手动浏览器访问（T19 端到端覆盖）

---

## T17 — Dockerfile

**文件**：`Dockerfile`

**实现**：`python:3.11-slim` 基础 → 装 `unrar` → pip install → 复制源码 → 默认 CMD 跑 web（compose 覆盖）

**验证**：`docker build -t cracker .` 成功

---

## T18 — docker-compose

**文件**：`docker-compose.yml`

**实现**：三服务（redis/web/worker）+ 两卷（uploads/data）（见设计 §8）

**验证**：`docker compose config` 校验通过

---

## T19 — 端到端集成

**文件**：`tests/test_e2e.py`（可选）或手动脚本

**步骤**
1. `docker compose up -d`
2. 浏览器访问 `http://localhost:5000`
3. 上传带密码 zip（密码 `abc`）
4. 选暴力策略 charset=`abc`、min=max=3
5. 提交 → 详情页进度 → 成功显示 `abc`
6. 测试取消、字典、掩码各一次
7. `docker compose down`

**验证**：四种场景全部正确

---

## 执行约定

- 每完成一个任务：跑该任务测试 + 全量回归 → 全绿后可提交（提交需用户明确同意）
- 任务间依赖严格按依赖图
- 发现设计缺漏时回到设计文档修订再继续
