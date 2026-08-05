# linovel 轻小说下载工具

从 linovelib.com 与 wenku8.net 下载小说章节/整本，生成 TXT、EPUB、PDF 或 HTML。
下载期间支持键盘暂停、继续和安全退出。

两个来源的缓存统一以 `<来源>_<书籍ID>` 命名（如 `linovelib_204`、
`wenku8_2253`），相同数字 ID 的书籍不会互相覆盖；`clear`/`list`/`book all`
均按此命名区分来源。`page` 命令按 URL 域名自动识别来源，无需显式指定。
旧的无前缀缓存目录会在首次运行时自动迁移到 `linovelib_` 前缀。

## 安装

```bash
pip install -e .                    # 安装（Python 3.9+，含 Textual TUI）
pip install -r requirements.txt     # 不使用打包安装时，用 requirements 安装
```

需要 Python 3.9+，不再依赖系统 curl。安装后可使用 `linovel` 命令，
也可直接运行源码入口 `python linovel.py`。

## 用法

### 书籍编号（小说 ID）

命令中的书籍编号是 linovelib URL 里紧跟在 `/novel/` 后面的正整数，
不是搜索结果序号、卷号或章节号。例如：

示例地址：`https://www.linovelib.com/novel/204/22520_3.html`

| 地址部分 | 含义 |
| --- | --- |
| `/novel/204/` | `204` 是书籍编号 |
| `22520` | 章节编号 |
| `_3` | 该章节的第 3 页 |

因此，下载这本书使用 `python linovel.py book 204`；只下载示例章节使用
`python linovel.py chapter 204 22520`。`book -v 2` 中的 `2` 是目录里的第 2 卷，
与书籍编号无关。

- 从任意书籍或章节页面的地址栏中，取 `/novel/` 后面的第一段数字即可。
- `python linovel.py list` 会显示本地已有缓存的书籍编号（带来源前缀）。
- `book all` 不是书籍编号，只表示批量处理 `list` 中的全部缓存书籍；
  `book all -s wenku8` 只处理 wenku8 来源的缓存。
- 缓存目录以 `<来源>_<书籍编号>-<书名>` 命名（如 `linovelib_204-落第骑士英雄谭`）；
  同一本书重复运行会复用缓存。`book 204` 与 `book 204 -s wenku8` 使用不同缓存目录。

```bash
# 整本下载（自动提取书名/作者，含插图）
python linovel.py book 204

# 按卷/卷范围分段生成
python linovel.py book 204 -v 2            # 只导出第 2 卷 → 落第骑士英雄谭 2.epub
python linovel.py book 204 -v 2-5          # 第 2~5 卷合并 → 落第骑士英雄谭-第2-5卷.epub
python linovel.py book 204 -v 2,4-6        # 多选混合（卷号按目录顺序 1~N）

# 站点明确缺失的章节会在目录原位置生成“章节缺失”说明页
# --allow-partial 仅用于接受临时下载失败，并同样在原位置生成说明页
python linovel.py book 204 --allow-partial

# 显示顺序恢复出的隐藏章节及真实 ID（默认静默，仅报告无法恢复的章节）
python linovel.py book 204 --debug

# 脚本/自动化模式：仅显示警告、错误和最终输出
python linovel.py book 204 --quiet

# 生成适合阅读的 A5 PDF（含目录、书签、页码和原位置插图）
python linovel.py book 204 --format pdf
python linovel.py book 204 -v 2-5 -f pdf

# 可选：指定 PDF 使用的中文 TTF/TTC 字体
python linovel.py book 204 -f pdf --pdf-font C:\Windows\Fonts\Deng.ttf

# 生成浏览器阅读的 HTML（输出为 <书名>/ 文件夹：入口 html + chapters/ + assets/ + images/）
python linovel.py book 204 -f html

# 生成单个 UTF-8 TXT（插图在原位置标记为“【插图】”）
python linovel.py book 204 -f txt

# 将所有已缓存书籍批量导出为 HTML（复用缓存并补齐缺失内容）
python linovel.py book all -f html

# 将所有已缓存书籍批量导出为 TXT
python linovel.py book all -f txt

# 单章下载
python linovel.py chapter 204 22520 -t "第一章 拜入师门" -o 第一章.epub
python linovel.py chapter 204 22520 -t "第一章 拜入师门" -f pdf
python linovel.py chapter 204 22520 -t "第一章 拜入师门" -f txt

# 单页提取纯文本
python linovel.py page https://www.linovelib.com/novel/204/22520_3.html -o out.txt

# 统一主界面（单页面：URL 导入 + 默认参数编辑，Textual）
python linovel.py search     # 打开主界面
python linovel.py config     # 打开同一主界面（无参数时）
# 粘贴小说页面 URL → 自动填充来源/书籍 ID 并确认书名
# → 同一页修改默认参数（格式/速率/并发，保存后后续下载沿用）→ 下载
# 支持书籍页/目录页/章节页，如：
#   https://www.wenku8.net/book/13.htm
#   https://www.wenku8.net/novel/2/13/index.htm
#   https://www.linovelib.com/novel/204/catalog

# ---- wenku8.net 来源（第二个站点，GBK 页面自动处理） ----
# wenku8 书籍编号来自 https://www.wenku8.net/book/<ID>.htm 的 <ID>
python linovel.py book 2253 -s wenku8                  # 整本 → epub
python linovel.py book 2253 -s wenku8 -f txt           # 整本 → txt
python linovel.py book 2253 -s wenku8 -v 1 -f txt      # 只导出第 1 卷
python linovel.py book all -s wenku8 -f html           # 批量导出全部 wenku8 缓存
python linovel.py chapter 2253 82449 -s wenku8 -t "序章" -f epub
# page 命令按 URL 域名自动识别 wenku8
python linovel.py page https://www.wenku8.net/novel/2/2253/82449.htm -o out.txt
# wenku8 缓存以 wenku8_<ID> 命名，clear/list 直接使用该 ID
python linovel.py clear wenku8_2253

```

参数：`-f/--format`、`-o/--output`、`-t/--title`、`-a/--author`、`-v/--volumes`、
`--pace`、`--pdf-font 字体文件`、`-s/--source`（帮助信息按「输出/范围/下载控制/
来源/日志」分组展示；`--help` 可查看完整说明）。
- 三种粒度：整本（`book` 不带 `-v`）/ 卷（`book -v`）/ 章（`chapter`）
- 卷号按目录页顺序 1 起算（卷 0 也占一个序号）
- 单卷输出以卷名命名，多卷以书名+范围命名；书名作者不传则自动从页面提取
- **输出默认到 `output/` 目录**；传 `-o/--output` 则精确使用指定路径
- `book all` 处理 `linovel list` 列出的全部缓存书籍；批量模式不接受 `-o/-t/-a/-v`

```bash
python linovel.py clear                       # 不删除，仅显示安全用法
python linovel.py clear 204                   # 清理默认来源(linovelib)的书
python linovel.py clear linovelib_204         # 同上（显式前缀写法）
python linovel.py clear wenku8_204            # 清理 wenku8 来源的书
python linovel.py clear pages --dry-run       # 预览全部页面缓存
python linovel.py clear pages --yes           # 确认清理全部页面缓存
python linovel.py clear images --yes          # 确认清理全部图片缓存
python linovel.py clear all --yes             # 确认清理全部缓存
python linovel.py list               # 列出所有已缓存的书（ID/书名/页面/图片数）
```

`clear` 只接受小说 ID、`pages`、`images` 或 `all`；裸 ID 按默认来源
（linovelib）处理，带前缀 ID（如 `wenku8_204`）按来源处理。全量清理必须显式提供
`--yes`；使用 `--dry-run` 可先查看缓存组数、文件数和体积。删除范围始终限制在
`cache/pages/` 与 `cache/images/`，不会操作 `output/` 或项目中的其他目录。

## 完整性保护

- 目录中的 `javascript:cid(0)` 会沿上一章节最终页的 `nextpage` 恢复真实 ID
  （nextpage 为站点自身导航，恢复后不再额外校验标题）；
  无法恢复时才保留原目录位置并生成缺失说明页
- 任一正文页或图片下载失败时默认停止打包，并保留缓存供直接重试
- 只有显式传入 `--allow-partial` 才接受下载失败，并在原位置标注
- EPUB/PDF 使用临时文件完成打包后再原子替换，不会留下半成品

## PDF 阅读版

PDF 默认使用 A5 页面和适合中文长文阅读的行距（正文启用孤行/寡行控制），正文保持可搜索、
可复制。每卷和章节会生成目录项与阅读器书签，页脚显示书名（超长自动省略）和页码；
正文插图保持网页中的原始位置，卷首插图按原顺序排版，第一张插图章节图作为独立封面页并最大化适配，
缺失章节使用醒目的说明框标注。

图片在打包时自动缩放重编码（最长边 900px、JPEG 质量 85），PDF 体积约为原始图片的
三分之一，打包耗时也更短；打包进度显示在动态进度条上。

程序会自动寻找 Windows、Linux 或 macOS 的常见中文字体并嵌入 PDF（含 Windows 宋体
simsun）。找不到可用字体时使用 ReportLab 的中文 CID 字体；如需固定字形，可通过
`--pdf-font` 指定 TTF/TTC 文件。
PDF 与 EPUB 使用相同的完整性规则，缺少任何必要图片时不会生成残缺文件。

## 进度显示

终端输出使用 Rich，以蓝色目录、青紫进度、黄色打包/警告、绿色完成和红色失败区分语义。
TTY 中下载阶段只显示一条低密度动态进度：进度条、完成数和剩余时间；下载插图时追加简短子状态。
生成 PDF 时另显示一条打包进度，覆盖图片预处理和最终排版。
服务器限流（403/429）或请求重试时显示等待秒数和重试次数（图片通道退避上限 15 秒，
页面通道 60 秒）。
速度、百分比、成功/失败计数和长章节名不会挤进主进度行。失败详情在进度结束后统一显示一次。
重定向到文件时会自动降级为无 ANSI 控制符的文本日志，状态仍由文字标签表达。

默认日志在动态进度之外只显示任务摘要：书名/作者/ID、选中卷和条目数、缓存页面和
图片数量、打包章节/插图统计，以及最终文件路径、大小和总耗时。成功恢复隐藏章节保持
静默；`--debug` 显示其真实 ID，`--quiet` 则关闭普通摘要和进度。

### 暂停与退出

在交互式终端运行 `book` 或 `chapter` 命令时无需按 Enter：

- `P`：暂停；再次按 `P` 继续
- `Q`：安全退出，取消尚未开始的任务并保留缓存
- `Ctrl+C`：中断并执行相同的缓存清理流程

暂停会立即阻止新页面、图片请求及缓存解析继续推进。为了不破坏正在写入的缓存，
已经发出的单个网络响应会先完成，然后工作线程进入暂停。退出后重新运行原命令即可续传。
标准输入被重定向或不是真实终端时，快捷键监听会自动关闭。

## 速度与并发

**HTTPX 持久连接池 + 令牌桶双通道**：正文页默认 **5 请求/秒**（间隔 0.20 秒）、
图片约 **15 请求/秒**（间隔约 0.07 秒）。默认使用 4 个章节线程和全书共享的 6 个图片线程；
TCP/TLS
连接会被复用，不再为每个请求启动 curl 进程。速率用一个档位表达：

```bash
python linovel.py book 204 --pace fast          # 更快（页面 20/s, 图片 50/s）
python linovel.py book 204 --pace conservative  # 保守（页面 2/s, 图片 5/s，反爬敏感时）
python linovel.py book 204 -d 0.05 --image-delay 0.02  # 高级：精确覆盖各通道间隔秒
```

- 限速：令牌桶精确控制全局速率，并发只重叠网络等待、不产生请求突刺
- 限流窗口：403/429 时按站点 `Retry-After`（或内置退避）冻结对应通道并回到基线速率，
  页面通道在无限流时段自动爬升（上限 15 请求/秒）；页面退避上限 30 秒、图片 15 秒
- 章节流水线：一章先以页面通道满速抓完所有页，再批量并发下载图片，
  页面下载不再被单页图片阻塞
- 正文页与图片走独立限速器（CDN 远比主站宽容）
- 403/429 会触发全通道退避；连接/读取超时采用三次渐进短重试，避免单页卡住数分钟
- 所有插图任务共用一个图片池，避免嵌套线程膨胀
- 章节间并行；章节内分页串行（页数靠「下一页」动态发现）
- 插图完成后按页内顺序还原

## 缓存与断点续传

`cache/pages/<来源>_<小说ID>-<书名>/`（章节页 HTML）、
`cache/images/<来源>_<小说ID>-<书名>/`（图片）为隔离缓存目录，默认位于当前工作目录。
书名在目录页/正文解析出后写入目录名（单卷下载时用卷名），书名未知前暂用
`cache/pages/<来源>_<小说ID>/`，随后自动重命名；再次运行时自动复用已有命名目录。
图片文件名包含 URL 哈希，避免不同章节或小说相互覆盖。
**中断后重新运行同一条命令即续传**，已下载的内容秒过。

## 配置文件（可选）

在项目根目录放置 `config.json` 可持久化常用参数，避免每次重复输入。
优先级：**命令行参数 > config.json > 内置默认**。

```json
{
  "source": "linovelib",
  "format": "epub",
  "pace": "normal",
  "workers": 4,
  "image_workers": 6
}
```

支持 `source`、`format`、`pace`、`workers`、`image_workers` 五个键；
无效值会被忽略并在运行时给出警告。命令行显式参数始终覆盖配置文件。

### 交互式配置 TUI

```bash
python linovel.py config            # 打开主界面（默认设置页签）
python linovel.py config --show     # 只显示配置文件内容与生效配置
python linovel.py config --reset    # 删除 config.json，恢复全部默认
```

`config`（无参数时）与 `search` 进入同一个 [Textual](https://textual.textualize.io/)
主界面（单页面）：顶部粘贴小说 URL，解析后自动填充来源与书籍 ID 并
确认书名；下方是默认参数表单（格式/速率下拉、并发数字输入），
「下载」会先保存参数再退出下载，「保存默认参数」只持久化。
保存只写入与默认不同的键。无真实终端时自动降级为提示。

## 注意事项

1. 网站反爬敏感：遇大量 403 / 重试变多时调低 `--workers`、调大 `--delay`
2. 不要开两个进程跑同一本书（两个进程同时写同一缓存文件有风险）
3. 图片 CDN（readpai.com）有防盗链，必须带 Referer（工具已内置）
4. 工具固定请求明文响应（`Accept-Encoding: identity`），规避站点异常压缩流
5. 中文 Windows 下重定向输出默认 GBK，标题里的「・」等字符会崩——工具已内置 UTF-8 强制
6. 内容版权归原作者与网站所有，本工具仅用于个人离线阅读

## 多源架构

两个来源在程序中完全对等，统一由 `site/__init__.py` 的 `SITES` 注册表管理：

| 注册项 | 作用 |
|---|---|
| `client` | 站点适配器类（实现 `SiteClient` 接口） |
| `base_url` | 请求根地址（`DownloadSettings.base_url` 自动推导） |
| `domains` | `page` 命令按 URL 域名自动识别来源 |

新增小说源的步骤：在 `site/` 下实现一个 `SiteClient` 适配器
（参考 `site/wenku8.py`，约 200 行），在 `SITES` 注册一条记录即可；
CLI、配置、运行时和缓存命名全部自动生效，不需要改动业务层。

## 项目结构

```text
EbookHack/
├── linovel.py                 # 源码目录启动器
├── pyproject.toml             # 包配置、依赖和 linovel 命令入口
├── cache/                     # 统一运行缓存（自动生成、Git 忽略）
│   ├── pages/<小说ID>-<书名>/
│   └── images/<小说ID>-<书名>/
├── src/ebookhack/
│   ├── cli.py                 # 参数解析、快捷键与进程退出码
│   ├── commands.py            # book/chapter/page/clear/config 命令编排
│   ├── config.py              # 单次运行的不可变下载配置
│   ├── config_ui.py           # config.json 查看与重置（config --show/--reset）
│   ├── home_tui.py            # 统一主界面：搜索 + 设置页签（Textual）
│   ├── models.py              # Book/Volume/Chapter 领域模型
│   ├── errors.py              # 分层应用异常
│   ├── runtime.py             # 显式创建和释放各层依赖
│   ├── core/                  # 基础设施
│   │   ├── cache.py           # 路径、缓存读写、命名目录与文件名安全
│   │   ├── control.py         # P/Q 热键、线程暂停门与安全退出
│   │   ├── network.py         # HTTP/1.1 连接池、限速、超时与重试
│   │   └── ui.py              # Rich 终端主题、阶段信息与低密度进度
│   ├── site/
│   │   ├── __init__.py        # SITES 注册表：客户端/base_url/域名识别
│   │   ├── protocols.py       # 站点适配器接口（SiteClient）
│   │   ├── linovelib.py       # linovelib URL、HTML 解析与隐藏章节恢复
│   │   └── wenku8.py          # wenku8 URL、GBK 解析、单页章节与目录路径解析
│   ├── services/
│   │   ├── downloader.py      # 书籍下载流水线与章节并发
│   │   └── assets.py          # 全书共享的图片下载池
│   ├── publishers/
│   │   ├── common.py          # 图片校验与原子输出
│   │   ├── txt.py             # UTF-8 纯文本与插图位置标记
│   │   ├── epub.py            # EPUB 3 渲染
│   │   ├── html.py            # 浏览器阅读 HTML（含目录与插图）
│   │   └── pdf.py             # A5 PDF、目录、书签与中文字体
│   └── __main__.py            # python -m ebookhack 入口
└── tests/                     # 按站点/服务/发布器/基础设施分层测试
```

运行时数据流为 `CLI → DownloadService → SiteClient → Book → Publisher`
（`SiteClient` 由 `--source` 选定，如 `LinovelibClient` / `Wenku8Client`）。
各命令通过 `ApplicationRuntime` 获得独立的配置、暂停控制器和 HTTP 客户端；导入模块不会
创建连接池或修改全局并发数。站点解析、下载业务和各格式渲染之间只传递明确的数据模型。

运行测试：

```bash
python -m unittest discover -s tests -v
```

## 主要模块

| 模块/类型 | 作用 |
|---|---|
| `HttpFetcher` | HTTP/1.1 持久连接池、流式原子下载与分类重试 |
| `LinovelibClient` | linovelib 目录、正文解析和顺序恢复隐藏章节 |
| `Wenku8Client` | wenku8 目录路径解析、GBK 解码与单页章节下载 |
| `DownloadService` | 章节分页、并发调度、完整性保护和结构化结果 |
| `AssetDownloader` | 下载并复用正文插图和卷首插图缓存 |
| `Book / Volume / Chapter` | 下载层与发布层之间的显式领域数据 |
| `TxtPublisher` | 生成 UTF-8 纯文本，保留卷章结构、插图位置和缺失说明 |
| `EpubPublisher` | 标准库生成 EPUB（manifest/spine、nav/NCX 双目录、封面图、黑体 CSS） |
| `HtmlPublisher` | 生成浏览器阅读 HTML（入口目录页、按话正文页、共享 CSS/JS、原位置插图） |
| `PdfPublisher` | 生成可搜索的 A5 PDF、目录、书签、页码和嵌入字体 |
| `ApplicationRuntime` | 组装并管理一次命令所需的全部有状态依赖 |
| `ProgressUI` | Rich 低密度进度 UI（TTY 动态 / 纯文本日志自适应） |
| `CacheStore` | 路径、按小说 ID/书名管理页面与图片缓存 |

## 许可证

本项目采用 [MIT License](LICENSE)。
