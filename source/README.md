# 研途搭子 (Study Companion)

AI 考研复习智能体 —— 上传复习资料，AI 自动出题、批改、诊断薄弱点。

**Team AAA**：林锶堉 · 吴圣林 · 黄添铨 · 何星宇

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 启动（无需 API Key 也能跑，内置演示题库）
python app.py

# 3. 浏览器打开
# http://127.0.0.1:5000
```

## 配置真实 AI（可选，推荐）

本项目通过 **OpenAI 兼容的 Chat Completions 接口**调用大模型，用于「根据资料真实出题」和「语义批改」。
默认指向 Kimi / Moonshot，也兼容 DeepSeek、OpenAI 及任意 OpenAI 兼容网关，只需设置环境变量：

> **更简单的方式（推荐）**：复制 `.env.example` 为 `.env`，填入密钥，然后双击 `demo.bat` 启动——无需每次手动设环境变量。`.env` 已被 `.gitignore` 忽略，不会提交到仓库。详细步骤见 `演示指南.md`。

| 环境变量 | 说明 | 默认值 |
|----------|------|--------|
| `AI_API_KEY` | 必填，API 密钥；未配置时自动回退到内置题库与规则评分 | 无 |
| `AI_BASE_URL` | 接口地址 | `https://api.moonshot.cn/v1` |
| `AI_MODEL` | 模型名 | `moonshot-v1-8k` |
| `AI_TIMEOUT` | 超时秒数 | `60` |

PowerShell 示例（Kimi）：

```powershell
$env:AI_API_KEY = "sk-xxxx"
$env:AI_BASE_URL = "https://api.moonshot.cn/v1"
$env:AI_MODEL = "moonshot-v1-8k"
python app.py
```

DeepSeek 示例：

```powershell
$env:AI_API_KEY = "sk-xxxx"
$env:AI_BASE_URL = "https://api.deepseek.com/v1"
$env:AI_MODEL = "deepseek-chat"
python app.py
```

> 未配置 `AI_API_KEY` 时应用照常运行（演示模式）：出题用内置题库、批改用规则评分；配置后即切换为真实 AI 出题 + 语义批改。

## 功能

- 资料上传：文本粘贴 + 文件上传（TXT / MD / PDF，自动提取文本，PDF 依赖 pypdf）
- AI 自动出题：根据资料内容调用大模型生成简答题（题干 / 参考答案 / 考点分析）
- 在线答题与语义批改：AI 理解答案语义综合打分与点评（0-100），并附参考答案与考点分析
- 学习数据统计
- 无 API Key 时自动回退到内置题库与规则评分，保证流程可演示

## 技术栈

- 后端：Python Flask + SQLite
- 前端：HTML / CSS / 原生 JS
- AI：OpenAI 兼容接口（Kimi / DeepSeek / OpenAI 等），仅用标准库 `urllib`，无需额外 SDK
- 文件解析：pypdf（PDF 文本提取）

## 团队分工

| 学号 | 姓名 | 角色 |
|------|------|------|
| 3124004476 | 林锶堉 | 后端 / 架构 |
| 3124004485 | 吴圣林 | 前端 / UI |
| 3124004470 | 黄添铨 | PM / 文档 |
| 3124004467 | 何星宇 | AI / 运维 |

## 接口说明

- `POST /api/material` — 文本粘贴保存资料 `{title, content}`
- `POST /api/upload` — multipart 上传文件（`file` 字段，可选 `title` 表单字段）
- `POST /api/generate_questions` — 按 `material_id` 生成题目，返回 `source: 'ai' | 'mock'`
- `POST /api/answer` — 提交答案，返回 `score / feedback / reference / analysis / source`
- `GET /api/stats` — 学习统计
- `GET /api/status` — AI 配置状态

## 当前实现边界

- PDF 仅支持文字型 PDF（可提取文本）；扫描件 / 图片型 PDF 需要 OCR，暂不支持。
- AI 出题与批改依赖外部大模型接口，网络或配额异常时会静默回退到本地演示逻辑。
- 薄弱点诊断、变式题推送等仍为后续工作。

## 自动化测试

```bash
python -m unittest discover -s tests -v
```

测试使用独立临时数据库，覆盖资料保存、文件上传（TXT / MD / PDF / 非法扩展名）、题目生成、AI 出题与语义批改（mock 模拟）、失败回退、作答与统计接口。需要单独运行演示数据库时，可设置 `DATABASE_PATH` 环境变量。

## 版本发布建议

完成一组可演示功能后，在 GitHub 创建 Release。版本号可采用语义化版本规范，例如 `v1.0.0-alpha.1`；Release 说明应列出新增功能、修复问题、测试结果和已知限制。
