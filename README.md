# 刷题小站

一个**单用户、可自托管**的刷题网站。支持选择题、判断题、填空题和简答题；简答题可以上传图片并对照参考答案自评；支持 Excel / CSV 批量导入、错题本、收藏、学习统计和限时模拟考试。

![首页截图](docs/screenshots/home.png)

## 功能

- 五种题型：单选、多选、判断、填空、简答；题干、选项、解析、参考答案都可以带图片。
- 简答题：文字 + 最多 6 张图片作答；提交后展示参考答案，自评对错。
- 题库：分类、多个标签；每题一个分类；题目软停用，不丢历史数据。
- 导入：`.xlsx`、`.csv`，或者“表格 + `images/` 文件夹”的 `.zip`；先全量校验和预览，确认后才在一个事务中写入。
- 练习：按来源、分类、标签、题型筛选；顺序或随机；可设置本轮题量；提交后立即判分并展示解析。
- 错题本：答错自动加入，答对不会自动移除，需要手动标记掌握。
- 收藏：练习、考试回顾中都可以收藏，可单独练收藏题。
- 统计：覆盖题数、总作答、正确率、最近 14 天练习、按分类和题型统计。
- 模拟考试：在管理后台手动组卷，设置顺序、每题分值和考试时长；客户端倒计时、刷新续答、服务端超时交卷；交卷后汇总得分，简答题逐题自评并更新错题本。
- 入口：单密码登录，无注册；刷题端和管理后台共用登录状态。
- 图片：JPG / PNG / WebP / HEIC，自动处理 HEIC、旋转、压缩和 EXIF；图片通过登录保护的 `/media/` 路由访问。
- 备份：包含 SQLite 数据库和全部图片；网页可创建并下载，命令行可恢复。
- 部署：Docker Compose；GitHub Actions 自动测试并构建 GHCR 镜像；可选 Caddy 自动 HTTPS。

![练习截图](docs/screenshots/practice.png)

![考试截图](docs/screenshots/exam.png)

## 技术栈

- Python 3.13、Django 5.2 LTS、Gunicorn
- SQLite（WAL）+ 本地图片文件夹（同一个 Docker 持久卷）
- 服务端模板 + Bootstrap 5 + Bootstrap Icons + HTMX + 少量原生 JavaScript
- openpyxl、Pillow、pillow-heif、nh3
- pytest / pytest-django / Ruff
- GitHub Actions + GHCR + 可选 Caddy

选择单体架构的原因见 [ADR-0001](docs/adr/ADR-0001-stack-and-deployment.md)。

## 快速开始（本地 Docker）

需要 Docker 和 Docker Compose。

```bash
cp .env.example .env
# 编辑 .env，至少修改 SECRET_KEY、APP_PASSWORD
docker compose up -d --build
```

打开 <http://127.0.0.1:8000>。

- `.env.example` 里的 `SECRET_KEY` 和 `APP_PASSWORD` 是占位值，应用和初始化命令会拒绝它们；请一定替换成自己的值。
- 首次启动时容器会执行迁移，并用 `APP_USERNAME`（默认 `owner`）和 `APP_PASSWORD` 创建唯一访问账号。
- **账号创建后，修改 `.env` 里的 `APP_PASSWORD` 不会重置密码**。请登录后在“设置与备份”里改密码。
- 忘记密码可以在服务器执行：

```bash
docker compose exec app python manage.py ensure_owner --reset-password --password '新的强密码'
```

- 想看示例内容，可以执行：

```bash
docker compose exec app python manage.py seed_demo
```

- 生成 `SECRET_KEY` 的方式：

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

> `.env` 不要提交到 Git。生产环境务必设置 `DEBUG=0`。默认只把应用绑定在 `127.0.0.1:8000`；局域网手机访问可临时设置 `APP_BIND=0.0.0.0`，但不要在没有 HTTPS 和防火墙的情况下直接暴露到公网。

### 导入题库

1. 登录后进入“导入题库”，下载 Excel 或 CSV 模板。
2. 同一行一题，列名和填写方式见模板中的“填写说明”和“示例”工作表。
3. 不带图片时直接上传 `.xlsx` / `.csv`；带图片时把表格和 `images/` 文件夹一起打包成 `.zip`。
4. 上传后查看校验结果，确认无误再点击“确认导入”。

图片字段示例：

```markdown
![图1](images/q1.png)
```

答案写法：

| 题型 | 写法 |
|---|---|
| 单选题 | `A` |
| 多选题 | `ABD` |
| 判断题 | `对` / `错` |
| 填空题 | `北京||上海`；同一空多个写法用 `|`，如 `北京|Beijing` |
| 简答题 | 参考答案写在“参考答案”列 |

注意：

- 只读取第一张工作表的第一个非空行作为表头。
- 多选题至少要有两个正确选项；单选题恰好一个。
- 不支持旧版 `.xls`；不支持 Excel 内嵌图片（请使用 zip 附带图片）。
- 单次导入上限默认 5,000 题；有错误时不会部分导入。
- 外链 `http(s)` 图片不会被下载，仍指向外部地址；建议把图片放进 zip 自托管。

### 管理后台

点击侧边栏“管理后台”进入 `/admin/`，使用站点访问密码对应的同一个登录态。

- 题目：增删改、分类、标签、选项、填空、Markdown 图片上传；选择题会校验选项数量和正确选项。
- 分类、标签：增删改。
- 试卷：手动挑题、设置顺序和每题分值、设置考试时长。
- 题目采用停用策略，不会物理删除；可在列表批量停用/启用。

## 生产部署（Docker + 可选 HTTPS）

`.env` 至少需要：

```dotenv
SECRET_KEY=<长随机字符串>
APP_PASSWORD=<首次启动时的强密码>
DEBUG=0
ALLOWED_HOSTS=quiz.example.com
CSRF_TRUSTED_ORIGINS=https://quiz.example.com
DOMAIN=quiz.example.com
APP_IMAGE=ghcr.io/<github-owner>/<repo>
IMAGE_TAG=latest
TRUST_X_FORWARDED_FOR=1
SESSION_COOKIE_SECURE=1
CSRF_COOKIE_SECURE=1
```

前提：域名已解析到服务器，服务器可访问 80/443 端口。

```bash
docker compose --profile https pull app
docker compose --profile https up -d
```

Caddy 会自动申请证书并反向代理到应用。应用端口默认只绑定宿主机的 `127.0.0.1`，不直接暴露到公网。更多说明见 [部署说明](#部署与更新)。

如果你没有公网服务器，也可以先只在本机或 NAS 上运行，再通过 Tailscale / Cloudflare Tunnel 等私有网络方案访问；不要把没有 HTTPS 的端口直接暴露到公网。

### GitHub 镜像构建

仓库推送到 GitHub 后，`.github/workflows/ci.yml` 会：

1. 安装依赖、执行 Ruff、Django 检查与迁移检查；
2. 运行全部 pytest 测试；
3. 在 `main` 分支或 `v*` 标签上构建镜像并推送到 GitHub Container Registry（GHCR）。

镜像名称为 `ghcr.io/<owner>/<repo>`，会生成 `latest`、分支、标签和 `sha-*` 标签。工作流默认主干分支为 `main`，如果你使用其他分支名请改 workflow。

如果 GHCR 镜像保持私有，服务器拉取前需要登录：

```bash
docker login ghcr.io -u <github-user>
# 密码输入一个带 read:packages 权限的 GitHub PAT
```

也可以在 GitHub 的 Packages 设置中把镜像设为公开。

### 部署与更新

```bash
# 首次或更新后拉取镜像
docker compose pull app
docker compose up -d app

# 查看运行状态与日志
docker compose ps
docker compose logs -f app
```

- 每次容器启动都会执行数据库迁移。
- 使用版本标签回滚：把 `.env` 的 `IMAGE_TAG` 改成之前的 `sha-*` 或版本标签，再 `docker compose up -d app`。
- 数据都在 named volume `app_data` 的 `/data` 下；重建镜像不会删除题库。

## 备份与恢复

### 创建备份

在“设置与备份”页面点击“创建并下载完整备份”，或在服务器执行：

```bash
docker compose exec -T app python manage.py backup --keep 14
```

备份 zip 保存在数据卷的 `/data/backups/` 中，包含：

- `db.sqlite3`（SQLite 一致性快照）
- `media/`（全部题目图片和作答图片）
- `manifest.json`

建议把备份定期复制到另一台设备。GitHub Actions 不会备份服务器数据。

### 恢复备份

恢复会替换当前数据库和图片，**操作前请停止网站服务**。命令默认会先为当前数据创建一份安全备份。

```bash
# 如果备份在宿主机，先放进容器数据目录
docker compose cp ./backup-YYYYMMDD-HHMMSS-xxxxxx.zip app:/data/backups/

docker compose stop
docker compose run --rm --no-deps app \
  python manage.py restore /data/backups/backup-YYYYMMDD-HHMMSS-xxxxxx.zip --yes
docker compose up -d
```

如果使用了 HTTPS profile，恢复后请用同样的 profile 启动：

```bash
docker compose --profile https up -d
```

恢复完成后重启容器会执行迁移。备份 zip 含密码哈希和图片，请按敏感数据保护。

## 安全说明

- 所有页面受全局登录中间件保护；静态资源由 WhiteNoise 在登录中间件之前提供；媒体文件和导入暂存目录需要登录。
- 单个访问密码只用于创建一次账号，密码使用 Django 安全哈希保存。
- 登录失败有限流（默认 5 次 / 600 秒窗口，锁定 300 秒）；反向代理场景推荐设置 `TRUST_X_FORWARDED_FOR=1`，并确保应用端口不直接对公网开放。
- 上传图片按文件内容校验、限制大小和格式；不接受 SVG；图片会重新编码。
- 生产环境请使用 HTTPS、设置 `DEBUG=0` 和安全的 cookie 配置；不要把 `.env` 提交到仓库。
- Markdown 渲染经过 nh3 白名单清洗。
- 没有多账号、注册和角色权限；这是面向单个使用者的设计。

## 开发与测试

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# 本地开发把 DEBUG 改成 1，并设置 SECRET_KEY、APP_PASSWORD
python manage.py migrate
python manage.py ensure_owner
python manage.py seed_demo        # 可选
python manage.py runserver
```

测试和检查：

```bash
pytest -q
ruff check .
python manage.py check
python manage.py makemigrations --check --dry-run
```

测试使用 `config/settings_test.py`，不依赖生产 `.env`。测试覆盖：

- 登录、限流、后台保护和媒体访问
- 题目判分和答案不泄漏
- 练习流程、简答题图片、自评、错题本、收藏、筛选
- Excel / CSV / zip 导入、图片校验、错误批次不写入
- 模拟考试、保存与退出、超时自动交卷、自评、多选和填空判分
- 图片格式转换（含 HEIC）、备份恢复、统计、管理后台校验

## 数据与容量

- 单用户，SQLite；适合个人题量（按 1 万题以内设计）。
- 单次导入上限默认 5,000 行、250 MB，单张图片 10 MB，简答题每轮最多 6 张图片。
- 所有限制可通过 `.env` 中的变量调整；具体变量见 `.env.example`。
- 题目图片和作答图片都存放在本地数据卷，没有外部对象存储依赖。

## 项目结构

```text
config/                 Django 设置、URL、测试设置
study/
  models.py             题目、选项、填空、练习、考试、导入、错题、收藏
  services/
    grading.py          客观题判分
    responses.py        表单答案解析
    practice.py         练习状态
    exams.py            考试状态机与自动交卷
    imports.py          Excel/CSV/zip 解析和导入
    images.py           图片校验、转码、保存
    backups.py          备份与恢复
    stats.py            统计
  views/                页面与 JSON/媒体视图
  templates/study/      页面模板
  static/study/         站点样式与脚本
  management/commands/  ensure_owner、backup、restore、seed_demo、cleanup_imports
  tests/                pytest 测试
docs/                   需求、设计、测试和追踪文档
Caddyfile               可选 HTTPS 反向代理配置
Dockerfile
docker-compose.yml
```

## 文档

- [项目概览](docs/00-项目概览.md)
- [需求规格说明书](docs/01-需求规格说明书.md)
- [需求模型](docs/02-需求模型.md)
- [体系结构设计](docs/03-体系结构设计.md)
- [界面设计](docs/04-界面设计.md)
- [详细设计](docs/05-详细设计.md)
- [测试计划与用例](docs/06-测试计划与用例.md)
- [追踪矩阵](docs/07-追踪矩阵.md)
- [ADR-0001：技术栈与部署](docs/adr/ADR-0001-stack-and-deployment.md)

## 已知边界

- 以单用户、单密码为前提，不做注册与多租户。
- 多选和填空采用全对才算正确；不做部分得分。
- 不提供 GitHub Pages 静态版本：需要后端、数据库和图片存储。
- 暂不导入 Word / PDF，不解析 Excel 内嵌图片，不支持 `.xls`。
- 模拟考试是固定试卷人工组卷；不提供按规则随机抽题生成的试卷。
- 简答题只能对照参考答案自评，不判断文字语义。
- 练习和考试历史会引用题库的当前题目内容：修改题目文字、选项或参考答案后，旧记录的回顾展示会随之变化；已经保存的作答、对错和分数不会改变。建议在考试期间不要编辑试卷中用到的题目。
- 版本 v1.0.0。
