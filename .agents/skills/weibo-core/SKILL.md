---
name: weibo-core
description: Operate the local weibo-core CLI to log in to Weibo, resolve account names or UIDs, crawl/export posts, download original images, highest-available-quality videos, and Weibo audio, and process TXT account lists. Use this skill whenever the user asks to抓取微博账号帖子、按微博名称或 UID 导出、批量同步微博账号、下载微博原图、视频或音频、检查微博登录，或处理 weibo-core。浏览器版使用可见 Chromium 登录和双源翻页。
---

# weibo-core

在项目根目录确认 Node.js 20+、已安装依赖、Chromium 和可导入 Playwright 的 Python。可通过 `WEIBO_PYTHON` 指定解释器。不要自动安装浏览器或控制库。源码修改后运行 `npm run build`。

先运行 `node bin/weibo.js status`。有效时直接使用已有会话，失效时运行 `node bin/weibo.js login` 打开可见官方登录页，由用户完成登录。无需等待 60 秒。校验成功才保存凭证。只有用户明确要求时运行 `logout`。

## 抓取命令

- 名称查 UID：`node bin/weibo.js lookup <账号名称>`
- 预览：`node bin/weibo.js list <UID> --limit 30`
- 按名称导出：`node bin/weibo.js export --name <账号名称>`
- 按 UID 导出：`node bin/weibo.js export <UID>`
- TXT 批量导出：`node bin/weibo.js sync <文件路径>`

TXT 每行可写数字 UID、微博主页 URL 或账号名称；空行、`#` 注释和重复项会自动处理。

## 媒体下载命令

- 解析单条媒体元数据：`node bin/weibo.js media <帖子ID/BID/链接> --json`
- 下载单条全部媒体：`node bin/weibo.js download <帖子ID/BID/链接>`
- 只下载原图/GIF/Live Photo 静态图：`node bin/weibo.js download <帖子> --images-only`
- 只下载视频/Live Photo 动态文件：`node bin/weibo.js download <帖子> --videos-only`
- 只下载微博音频：`node bin/weibo.js download <帖子> --audios-only`
- 从第一阶段 JSON 批量下载：`node bin/weibo.js batch-download <账号JSON>`
- 从第一阶段 JSON 只下载音频：`node bin/weibo.js batch-download <账号JSON> --audios-only`
- 按北京时间年份筛选下载：`node bin/weibo.js batch-download <账号JSON> --year 2026`
- 按北京时间年月筛选下载：`node bin/weibo.js batch-download <账号JSON> --year 2026 --month 8`

`--year`/`--month` 只筛选第一阶段 JSON 中按北京时间记录的帖子发布时间；`--month` 必须与 `--year` 同时指定。批量下载必须逐条执行“即时解析→立即下载”，不要预先解析全量帖子并保存 CDN URL。视频地址带短时签名并可能每次变化；CLI 会在地址临近过期或 CDN 返回 401/402/403/404/410 时刷新同一帖子的媒体详情并重试。第一阶段 JSON/CSV 始终只保存稳定帖子 ID 和 `url`，第二阶段 `download-manifest.json` 也不得保存临时 CDN URL 或 Cookie。

图片取详情接口的 `largest`，GIF 保持 `.gif`，Live Photo 同时保存静态图和 `.mov`。视频选登录账号当前可见的 `playback_list` 最高可用画质；这表示最高播放档，不保证等于上传原始母版。当前微博样本的视频是已含音轨的完整 MP4，可直接保存而无需额外拆分或合并。微博 `podcast_audio` 使用详情接口当次返回的签名 MP3 流，按“音频标题_北京时间发布时间_发布人账号名称.mp3”命名，标题缺失时使用 `audio`，并清洗路径非法字符。默认包含被转发原帖媒体，用户只要顶层微博时使用 `--no-retweet`。

下载目录为 `downloads/{账号名称}/{北京时间 YYYY-MM-DD_HH-mm-ss}_{微博ID}/`，账号根目录另有不含 URL 的 `download-manifest.json`。发布时间便于自然排序，微博 ID 避免同秒发布或时间修正造成冲突；缺少有效时间时使用 `unknown-time_{微博ID}`。完整文件默认跳过；中断遗留的 `.part` 会尝试 Range 续传；只有用户明确要求覆盖时才使用 `--force`。媒体详情请求使用保存的登录 Cookie，但下载器不会把 Cookie 转发给图片/视频 CDN。

默认抓取依次完整枚举高级搜索 `searchProfile` 和旧时间线 `mymblog`，再按帖子 ID 求并集；不要只用其中一个接口冒充全集，也不要并行交错同一账号的两个分页源。目标账号自己的转发必须保留；顶层作者 UID 不等于目标账号的活动卡、推荐项或占位对象会被排除。

两个接口的结果不是稳定的包含关系：同一账号在不同运行中，报告总数、实际返回条数和独有帖子都可能变化，后一次不保证大于或等于前一次。遇到这种波动时保留两个顺序抓取结果并按帖子 ID 去重，不要据单次运行推断某个接口永远更全。

批量 `sync` 会在正式抓取前先读取每个已解析账号的 `statuses_count`，仅作为规模估计并按从多到少排序；该数字不是最终帖子数，预检失败的账号排在末尾并在导出时重试。排序不改变账号并发、两个接口的顺序或并集规则。

默认导出会持续请求后续页直至两个数据源自然耗尽。CLI 使用可见网页滚动两个列表。不要把使用 `--limit`、`--max-pages` 或中途失败的结果描述成“全部帖子”。

终端提示“已自动排除非本人/无作者占位”表示列表接口混入了顶层作者 UID 不等于目标账号，或没有有效作者 UID 的对象；常见来源是“她赞过/她评论过”的活动卡、推荐/广告卡片，以及删除或私密后留下的空占位。这不是请求失败，也不是正文详情失败。目标账号自己的原创和转发仍会保留；同一对象若被两个分页源各返回一次，过滤计数可能各计一次。

## 浏览器分页

由 CLI 直接控制可见 Chromium，先提交六项全选的高级搜索，再重新打开主页翻页。名称查询、资料、正文和媒体详情在另一个可见 Chromium 页面同源请求，下载文件仍用原下载器。默认所有账号共享两个活动槽位。使用 `--slots N` 指定槽位数。仅传旧并发参数时保留原调度。三槽实测遇到 414，不能保证两槽始终不会限流。网页报错时检查窗口和终端显示的来源、页码，不把受限、失败或停滞当作自然耗尽。不要另开进程反复请求被限制的页面。长时间对照可使用 macOS 的 `caffeinate -i` 保持唤醒。

## 输出边界

- `export` 和 `sync` 默认写入 `data/{账号名称}/{uid}.json` 与 `.csv`。
- 时间字段遵循“绝对时刻存储、北京时间展示”：接口原始时间必须带明确时区，`createdAt`、`updatedAt` 保留 UTC ISO 8601；不要为了下游页面展示而重写为无时区的北京时间字符串。CLI 会显式显示北京时间，高级搜索 `endtime` 固定使用北京时间次日零点。
- 下游 fansite 合并脚本应原样保留 `createdAt`，只按绝对时刻排序；页面统一转换为北京时间显示。
- JSON 的完整键名、类型和含义以 README 的“JSON 键名完整对照”为准；`textHtml`、`textComplete` 仅供运行时正文补全使用，不会写入导出 JSON。
- 第一阶段输出以稳定帖子 `url` 为媒体入口，不保存会过期的图片或音视频 CDN 直链；微博音频另以 `audioTitle` 保存稳定标题，缺失时只按帖子 ID 请求详情补全标题。第二阶段下载清单只保存文件元数据和相对路径。
- `crawl.exhausted=true` 才表示两个分页源都自然耗尽；检查 `sourceStats`、`stoppedReason` 和 `filteredOutCount` 后再汇报覆盖情况。

## 测试与本地资料

- `npm test` 运行公开的 core 回归测试和时间测试，全部使用虚构账号、接口响应和固定绝对时刻，不联网；修改时间解析、显示或搜索截止边界后，另运行 `npm run test:time`，确认 `Asia/Shanghai`、`UTC`、`America/New_York` 三种环境结果一致。
- `test/local/` 可保存维护者自己的真实标识测试副本，`test-output/`、`data/` 与 `downloads/` 可保存联网调研和下载结果；这些目录均被 Git 忽略。不要展示、提交或把其中的真实账号资料复制进公开测试和文档。
- 修改源码或公开测试后运行 `npm test`。只有在任务明确要求真实接口验证且登录凭证有效时，才运行联网抓取。

## 安全边界

- 不展示、回显或提交 `.cache/weibo/credential.json`。
- 不提交 `.env`、`data/`、`downloads/`、`test-output/`、`test/local/` 或本地账号 TXT。
- 不覆盖仍然有效的凭证。
- 不自动安装浏览器控制库或下载浏览器二进制。
- 浏览器登录结束后关闭隔离会话；帖子抓取继续使用 CLI 的 HTTP API。
- 不打印解析得到的临时媒体直链，不在对话、第一阶段导出或下载清单中保存它们；只报告本地完成文件、画质、尺寸和校验值。
