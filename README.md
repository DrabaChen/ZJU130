# ZJU130 特别通联查询

2027 年浙江大学 130 周年校庆期间的特别通联活动查询站。爱好者输入呼号即可查看自己的通联记录和奖项进度，不需要注册或登录。

活动规则以仓库根目录的《活动企划》为准，面向访客的说明在 `site/rules.html`。机器可读的计分参数在 `rules/scoring.json`。

## 仓库怎么工作

维护者把活动电台的 ADIF 或 CSV 日志放进 `logs/` 并推送到 `main`。GitHub Actions 用 `scripts/build_index.py` 生成按呼号拆开的 JSON，再把 `site/` 发布到 GitHub Pages。

访客打开网页后只请求自己那个呼号的数据文件。日志本身在公开仓库里，任何人都能看到已上传的通联记录；请不要在日志里写入姓名、电话、住址或证件号。

```text
logs/                 维护者上传的正式日志
logs/examples/        虚构数据，只用于自检和本地预览
rules/scoring.json    校区、分组、奖项门槛
scripts/build_index.py
site/                 查询页
.github/workflows/pages.yml
```

## 本地预览

需要 Python 3.12 或兼容版本，不安装第三方包。

```powershell
python scripts/build_index.py --self-check
python scripts/build_index.py --examples
python -m http.server 8765 --directory site
```

浏览器打开 `http://127.0.0.1:8765/` ，查询虚构呼号 `ZJU130T`。示例构建会在页面上标明这不是真实通联。

正式数据用下面的命令生成。`logs/` 根目录还没有文件时，页面会显示尚未上传日志。

```powershell
python scripts/build_index.py
```

上传格式、校区写法和哪些错误会挡住发布，见 `logs/README.md`。

## 发布

1. 把本仓库推到 GitHub 的 `main` 分支。仓库需要公开，这样访客才能打开 Pages，日志也会一并公开。
2. 在仓库 Settings → Pages → Build and deployment 中，把 Source 选为 GitHub Actions。
3. 之后每次推送日志或规则，Actions 会先跑自检，再严格构建并发布。

严格构建发现缺呼号、缺校区或无法识别的记录时，这次发布会失败，已经在线的页面保持原样。

## 待确认

下面几项已经按企划写成了可运行的暂定口径，页面上会标明「尚未确认」。确认后改 `rules/scoring.json` 即可，不必先改页面脚本。

- 点名积分暂计入 2 米组。
- USB 与 LSB 合并为 SSB。
- 呼号不合并后缀，也不合并不同等级呼号。
- 60 米计入短波组；70 厘米等未列波段只展示、不计分。
- FM、CW、SSB 以外的模式按原模式单独计分。
- 时间按日志字面时间显示，不换算时区。
- `rules/scoring.json` 里的活动电台名册尚未启用。名册为空时，不因为呼号未登记而拒绝计分。
