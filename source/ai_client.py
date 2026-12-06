"""
AI 客户端：调用 OpenAI 兼容的 Chat Completions 接口完成真实出题与语义批改。

支持的平台（均为 OpenAI 兼容 /chat/completions 协议）：
- Kimi / Moonshot（默认）
- DeepSeek
- OpenAI
- 其他任意 OpenAI 兼容网关

配置方式（任选其一，无需任何 SDK，仅用标准库 urllib）：
1. 真实环境变量（优先级最高）
2. 项目目录下的 `.env` 文件（复制 `.env.example` 填入即可，已被 .gitignore 忽略）

配置项：
- AI_API_KEY   必填；未配置时 is_available() 返回 False，后端自动回退到本地示例题库 / 规则评分
- AI_BASE_URL  接口地址，默认 https://api.moonshot.cn/v1
- AI_MODEL     模型名，默认 moonshot-v1-8k
- AI_TIMEOUT   超时秒数，默认 60
"""
import json
import os
import urllib.error
import urllib.request


def load_dotenv(path=None):
    """极简 .env 加载：把 KEY=VALUE 写入 os.environ，已存在的环境变量优先。

    查找顺序：当前工作目录 → 本文件所在目录（source）。找不到或解析失败则静默跳过，
    不影响无 .env 时的正常运行。
    """
    if path is None:
        candidates = [os.path.join(os.getcwd(), ".env")]
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
        path = next((p for p in candidates if os.path.isfile(p)), None)
    if not path or not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


# 模块导入时即加载 .env（app.py 会先 import ai_client，因此 DATABASE_PATH 等也能从 .env 读到）
load_dotenv()

DEFAULT_BASE_URL = "https://api.moonshot.cn/v1"
DEFAULT_MODEL = "moonshot-v1-8k"
DEFAULT_QUESTION_COUNT = 5


def _config():
    """读取配置（每次调用实时读取，便于测试与运行时切换）。"""
    timeout = 60
    try:
        timeout = int(os.environ.get("AI_TIMEOUT", "60"))
    except ValueError:
        timeout = 60
    return {
        "api_key": os.environ.get("AI_API_KEY", "").strip(),
        "base_url": os.environ.get("AI_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/"),
        "model": os.environ.get("AI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL,
        "timeout": timeout,
    }


def is_available():
    """是否配置了 AI，可用于真实出题 / 语义批改。"""
    return bool(_config()["api_key"])


def model_name():
    """当前使用的模型名（用于前端状态展示）。"""
    return _config()["model"]


def chat(messages, temperature=0.3):
    """调用 /chat/completions 并返回 assistant 文本。失败时抛出异常，由调用方决定回退。"""
    cfg = _config()
    if not cfg["api_key"]:
        raise RuntimeError("未配置 AI_API_KEY")

    url = cfg["base_url"] + "/chat/completions"
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": temperature,
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + cfg["api_key"],
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=cfg["timeout"]) as response:
        body = response.read().decode("utf-8")
    result = json.loads(body)
    choices = result.get("choices") or []
    if not choices:
        raise RuntimeError("AI 接口未返回有效结果")
    message = choices[0].get("message") or {}
    content = message.get("content") or ""
    if not content.strip():
        raise RuntimeError("AI 接口返回空内容")
    return content.strip()


def _extract_json(text):
    """稳健地从模型输出中提取 JSON（容忍 ```json 围栏、前后多余说明文字）。"""
    if not text:
        return None
    text = text.strip()

    # 去掉 Markdown 代码块围栏
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    # 定位第一个 { 或 [
    start = -1
    for marker in ("[", "{"):
        pos = text.find(marker)
        if pos != -1 and (start == -1 or pos < start):
            start = pos
    if start == -1:
        return None

    # 定位最后一个 } 或 ]
    ends = [pos for pos in (text.rfind("]"), text.rfind("}")) if pos != -1]
    if not ends:
        return None
    for end in sorted(ends, reverse=True):
        candidate = text[start:end + 1]
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, ValueError):
            continue
    return None


def generate_questions(material_title, material_content, count=DEFAULT_QUESTION_COUNT):
    """根据资料内容调用 AI 生成题目，返回 [{question, answer, analysis}, ...]。"""
    prompt = (
        f"你是一名资深的考研辅导老师。请根据下面这份复习资料，生成 {count} 道简答题/问答题，"
        f"覆盖资料的核心知识点。\n\n"
        "要求：\n"
        "1. 题目必须严格基于资料内容，不得凭空编造或套用与资料无关的考点；\n"
        "2. 每道题都要包含题干、参考答案、考点分析；\n"
        "3. 只输出一个 JSON 数组，不要输出任何解释性文字，数组每个元素格式为：\n"
        '{"question": "题干", "answer": "参考答案", "analysis": "考点分析"}\n\n'
        f"资料标题：{material_title}\n\n资料内容：\n{material_content}"
    )
    content = chat(
        [
            {"role": "system", "content": "你是严谨、专业的考研辅导 AI，只输出合法 JSON。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.4,
    )
    data = _extract_json(content)
    if not isinstance(data, list):
        raise ValueError("AI 返回内容不是题目数组")

    questions = []
    for item in data:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        analysis = str(item.get("analysis") or "").strip()
        if question and answer:
            questions.append({"question": question, "answer": answer, "analysis": analysis})
    if not questions:
        raise ValueError("AI 未生成有效题目")
    return questions


def grade_answer(question, reference, analysis, user_answer):
    """对用户答案进行语义批改，返回 {"score": int, "feedback": str}。"""
    prompt = (
        "你是一名严格的考研阅卷老师，请对学生答案进行语义批改。\n\n"
        "评分要求：不要只做关键词匹配，要理解学生答案的语义，对照参考答案，"
        "从知识点完整性、准确性、逻辑清晰度三方面综合打分（0-100 的整数），"
        "并给出针对性、有帮助的点评。\n\n"
        f"题目：{question}\n"
        f"参考答案：{reference}\n"
        f"考点分析：{analysis}\n"
        f"学生答案：{user_answer}\n\n"
        '只输出一个 JSON 对象，格式为：{"score": 0到100的整数, "feedback": "点评文字"}，不要输出其他内容。'
    )
    content = chat(
        [
            {"role": "system", "content": "你是严格、公正的考研阅卷 AI，只输出合法 JSON。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
    )
    data = _extract_json(content)
    if not isinstance(data, dict):
        raise ValueError("AI 返回内容不是评分对象")

    feedback = str(data.get("feedback") or "").strip()
    try:
        score = int(data.get("score"))
    except (TypeError, ValueError):
        raise ValueError("AI 返回的分数无效")
    score = max(0, min(100, score))
    if not feedback:
        feedback = "已根据参考答案完成语义批改。"
    return {"score": score, "feedback": feedback}
