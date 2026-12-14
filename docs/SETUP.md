# 0.2 配置：自动发现与本地整理

首次接触 API 和本地模型，可先阅读 [API 与本地模型入门](API_AND_MODELS.md)。

先双击桌面的 **01**，或在项目目录双击 `start.cmd`。打开“信息源与设置”。博客候选采集不需要下面两项配置；陌生 YouTube 创作者发现需要密钥，自动观点整理需要已安装的本地模型。

## 一、免费 YouTube Data API 密钥

1. 打开 [Google Cloud 控制台](https://console.cloud.google.com/)，登录你自己的 Google 账号。
2. 点顶部项目选择器，选择“新建项目”。项目名称可以填 `01-radar`，创建后切换到它。
3. 打开 [YouTube Data API v3 页面](https://console.cloud.google.com/apis/library/youtube.googleapis.com)，确认选中了刚创建的项目，点“启用”。
4. 到“API 和服务”→“凭据”→“创建凭据”→“API 密钥”。本项目搜索公开内容，使用 API 密钥即可，不需要 OAuth 客户端或服务账号。
5. 编辑密钥，将“API 限制”设为仅允许 **YouTube Data API v3**。请求由本机 Python 服务发送，不能使用浏览器 HTTP Referer 限制；若你有固定公网 IP，可使用相应 IP 限制。避免启用无关付费服务。
6. 复制密钥，回到 **01 → 信息源与设置 → YouTube 自动发现**，粘贴进密码框，保存。密钥只写入被 Git 忽略的 `config.local.json`，页面状态只返回“已配置”，不返回密钥。
7. 点“更新日报”，更新完成后到“发现候选”查看。若显示搜索失败，检查所选项目、API 是否启用、密钥的 API 限制、配额和网络。配置密钥不能解决网络不可达。

**不要把密钥发到聊天、公开截图或 GitHub。** 更换密钥时填写新值；留空会保留现有密钥，“删除本地密钥”可清除。

程序每天每个关键词取一页、最多 25 条，默认 6 个中英文关键词。成功搜索按北京时间日期缓存；当天相同关键词重复更新会复用结果。更改关键词会发起新请求，可能增加配额使用。Google 的配额以控制台为准，不用旧文章中的额度数字作保证。

官方说明：[项目与 API 启用](https://developers.google.com/youtube/v3/getting-started)、[公开搜索参数](https://developers.google.com/youtube/v3/docs/search/list)。

## 二、免费本地模型

这一项需要安装软件并下载模型。模型尚未安装时不要在页面勾选启用。建议先用小模型评估整理质量，再考虑更大的模型；运行速度需要实际测试。

1. 从 [Ollama 官方 Windows 下载页](https://ollama.com/download/windows) 下载并安装。官方文档要求 Windows 10 22H2 或更新版本，以及符合要求的显卡驱动。
2. 启动 Ollama。安装包和模型会占用数 GB，默认装在用户目录；若 C 盘空间少，安装时可以用 `OllamaSetup.exe /DIR="D:\Apps\Ollama"` 更换安装目录。模型目录可在**用户环境变量**中设置 `OLLAMA_MODELS=D:\OllamaModels`，随后重启 Ollama。不要更改系统范围的环境变量。
3. 打开 PowerShell，执行：

   ```powershell
   ollama pull qwen3:4b
   ```

   这会联网下载 [Qwen3 4B 模型](https://ollama.com/library/qwen3:4b)。本应用不会自己下载安装或拉取模型。

4. 回到 **01 → 信息源与设置 → 免费本地模型**，点“检测本地服务”。应显示已连接，并列出 `qwen3:4b`。
5. 模型名填 `qwen3:4b`，勾选启用，保存，然后更新日报。服务固定连接本机 `127.0.0.1:11434`；拒绝已知云模型别名和返回远程主机的模型。生成后还会进行原文一致性复核，失败时保留候选；同一模型的复核仍不能代替人工阅读。
6. 自动整理有原文输入的个人博客；每张卡标记“模型整理 · 待人工核对”。视频搜索只返回标题和简介，**不会自动获得字幕**。到“发现候选”点“补原文 / 整理观点”，核对本人原作、填写实际提出者、粘贴字幕，再点“用本地模型整理”。阅读结果后保存确认。

小模型概括质量不足时，可以在空间充足的模型目录下载 `qwen3:8b`（约 5.2 GB），测试后把网页模型名改为 `qwen3:8b`。需要按实际显存与原文长度测试，不能仅按参数量保证质量。已启用本地模型的采集任务会在服务未运行时尝试后台启动已安装的 Ollama，复用现有服务；不会安装软件、下载新模型或占用其他程序的端口。

官方说明：[Windows 要求、安装和模型目录](https://docs.ollama.com/windows)、[本地 chat API](https://docs.ollama.com/api/chat)。

## 三、先用一张卡评估效果

按下面六项判断是否值得保留：谁提出、核心观点、有什么新意、依据或实践经历、原始时间与链接、可以怎样验证或使用。

- “新意”应解释与哪种常见说法不同，不能只写“很新颖”。
- “依据”应区分个人经历、实验数据、引用他人和未经证实的推断。
- “验证或使用”是建议，不冒充作者已完成的实验。
- 支持观点的引文从输入原文句子中选择。字段说明不能当作观点；生成后检查概括与原文的一致性。较长原文使用有标记的头尾节选，卡片注明阅读范围。这些检查不能证明观点成立，也不能保证小模型概括无误。
- 不想再看某位作者，点“屏蔽作者”；在设置里可以恢复。

抖音、B站、小红书当前只支持手动原作链接与字幕。后续接入要先验证公开、稳定、允许使用的数据渠道；不会绕过登录、验证码或访问限制。

## 四、抖音 / B站作品收集

左侧新增“抖音 / B站”工作台，可以保存中文方向和参考作者主页，并导入分享链接。B站可尝试读取作品资料；抖音暂仅收集链接。具体操作和全自动接入的限制见 [工作台说明](CHINESE_PLATFORMS.md)。

## 五、今日雷达优先显示的主题

今日雷达先列出标题含“优先词”的候选，再按相关度排。默认优先 vibe coding、AI 编程、独立开发和个人实验类标题。想换成别的方向，在 `config.local.json` 里加：

```json
"priority_terms": ["agentic commerce", "AI购物", "TikTok Shop"]
```

每项是普通词语（不是正则），不区分大小写，词中空格可多可少。写成 `[]` 则不设优先；删掉这一项恢复默认。修改后重启 01 生效。

## 六、关注方向（筛选标签）与每个方向的名额

默认标签是 AI / 个人 IP / 创业与应用。在 `config.local.json` 里加 `topics` 可以换成自己的方向，每个方向一组关键词（普通词语，不区分大小写），标题或简介命中任何一个就归入该方向；都不命中归“跨领域”：

```json
"topics": [
  {"id": "ai-tools", "label": "AI 工具", "terms": ["Claude Code", "AI 工具"]},
  {"id": "sea-ecom", "label": "东南亚电商", "terms": ["Shopee", "东南亚"]}
],
"topic_min": 4
```

`topic_min` 让每个方向在今日雷达里至少占这么多条（该方向有候选时），避免优先词把某个方向整个挤掉。不填为 0，即不预留。修改后重启 01 生效。

## 七、公开网站准时更新（cron-job.org）

GitHub 自带的定时任务经常推迟几个小时或直接跳过，所以改由免费的 cron-job.org 准时调用 GitHub 接口，效果等于手动点 **Run workflow**。GitHub 自带的定时任务保留，晚 37 分钟作为备用。

1. **GitHub 密钥**：头像 → Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token。
   - Repository access 选 **Only select repositories** → `01`。
   - Permissions → Repository permissions → **Actions** 选 **Read and write**，其余不动。
   - 生成后复制，只粘贴到 cron-job.org，不要写进代码或发给任何人。到期后重新生成并替换。
2. **cron-job.org**：新建 4 个任务，时区都选 `Asia/Shanghai`：

| 名称 | 时间 | 请求正文 |
|---|---|---|
| 01 日报 | 每天 00:00 | `{"ref":"main","inputs":{"daily":"true"}}` |
| 01 刷新 06 | 每天 06:00 | `{"ref":"main"}` |
| 01 刷新 12 | 每天 12:00 | `{"ref":"main"}` |
| 01 刷新 18 | 每天 18:00 | `{"ref":"main"}` |

   - 网址：`https://api.github.com/repos/zwt-ong/01/actions/workflows/daily-site.yml/dispatches`
   - 方法：**POST**
   - 请求头：`Authorization: Bearer 你的密钥`、`Accept: application/vnd.github+json`、`X-GitHub-Api-Version: 2022-11-28`
   - 成功时 GitHub 返回 **204**（没有内容），Actions 页面会出现一条 workflow_dispatch 运行记录。
