# ZJU130 特别通联查询

2027 年浙江大学 130 周年校庆期间的特别通联活动查询站。爱好者输入呼号即可查看自己的通联记录和奖项进度，不需要注册或登录。

活动规则以仓库根目录的《活动企划》为准，面向访客的说明在 `site/rules.html`。机器可读的计分参数在 `rules/scoring.json`。

## 仓库怎么工作

维护者把活动电台的 ADIF 或 CSV 日志放进 `logs/`，把活动电台呼号单独写进 `activators/roster.csv`，再推送到 `main`。GitHub Actions 用 `scripts/build_index.py` 生成按呼号拆开的 JSON，再把 `site/` 发布到 GitHub Pages。活动电台一览只读名册，不从日志里提取呼号。

访客打开网页后只请求自己那个呼号的数据文件。日志本身在公开仓库里，任何人都能看到已上传的通联记录；请不要在日志里写入姓名、电话、住址或证件号。

```text
logs/                 维护者上传的正式日志
logs/examples/        虚构数据，只用于自检和本地预览
activators/roster.csv 单独上传的活动电台名册
activators/examples/  虚构活动电台，只用于自检和本地预览
rules/scoring.json    校区、分组、奖项门槛
scripts/build_index.py
site/                 查询页、活动电台一览、活动规则
.github/workflows/pages.yml
```

## 本地预览

需要 Python 3.12 或兼容版本，不安装第三方包。

```powershell
python scripts/build_index.py --self-check
python scripts/build_index.py --examples
python -m http.server 8765 --directory site
```

浏览器打开 `http://127.0.0.1:8765/` ，在查询框输入虚构呼号 `ZJU130T`。示例构建里的活动电台卡片同样是虚构数据，不会出现在正式发布的页面上。

正式数据用下面的命令生成。`logs/` 根目录还没有文件时，页面会显示尚未上传日志。

```powershell
python scripts/build_index.py
```

上传格式、校区写法和哪些错误会挡住发布，见 `logs/README.md`。活动电台名册的写法见 `activators/README.md`。

## 发布

1. 把本仓库推到 GitHub 的 `main` 分支。仓库需要公开，这样访客才能打开 Pages，日志也会一并公开。
2. 在仓库 Settings → Pages → Build and deployment 中，把 Source 选为 GitHub Actions。
3. 之后每次推送日志或规则，Actions 会先跑自检，再严格构建并发布。

严格构建发现缺呼号、缺校区或无法识别的记录时，这次发布会失败，已经在线的页面保持原样。

当前账户若是 GitHub Free，这个仓库必须保持公开，网页才能继续在线。把仓库改成私人后，GitHub 会自动撤下 Pages。GitHub Pro、Team 或 Enterprise 可以从私人仓库发布公开网页；即使如此，查询页上的通联记录仍然公开，因为访客要能查到它们。原始日志文件本身不会出现在网页目录里。

## 已确认的计分口径

- 点名计入 2 米组，按场次累计。
- USB 与 LSB 都算 SSB。
- 呼号按完整字符串匹配，不同字符串视为不同呼号。
- 60 米和 70 厘米不参加本次活动，出现在日志中也不计分。
- USB、LSB 以外的模式各自单独计分。同一波段、同一校区上的 FM 和 FT8 各计 1 分。

## 仍待确认

- 时间按日志字面时间显示，不换算时区。
- 活动电台名册已用于页面展示，但尚未用于计分。`activators.enforce` 仍为关闭，不因为呼号未登记而拒绝计分。
