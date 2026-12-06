"""
研途搭子 - AI 考研复习智能体
Team AAA
"""
import io
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from flask import Flask, render_template, request, jsonify

import ai_client

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-only-change-me')
app.json.ensure_ascii = False  # 让 JSON 直接输出中文，便于调试

DB_PATH = os.environ.get('DATABASE_PATH', os.path.join(os.path.dirname(__file__), 'study.db'))

# 文件上传配置
ALLOWED_EXTENSIONS = {'txt', 'md', 'pdf'}
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
MAX_MATERIAL_CHARS = 200000

# ---------- 数据库初始化 ----------
def init_db():
    # sqlite3 的连接上下文只提交事务，不会关闭连接；closing 确保 Windows 可删除测试库。
    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS materials
                        (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, content TEXT, created_at TEXT)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS questions
                        (id INTEGER PRIMARY KEY AUTOINCREMENT, material_id INTEGER,
                         question TEXT, answer TEXT, analysis TEXT, created_at TEXT)''')
        conn.execute('''CREATE TABLE IF NOT EXISTS answers
                        (id INTEGER PRIMARY KEY AUTOINCREMENT, question_id INTEGER,
                         user_answer TEXT, score REAL, feedback TEXT, created_at TEXT)''')

# ---------- 模拟题库（无 API Key 时兜底）----------
MOCK_QUESTIONS = [
    {
        "question": "考研政治中，\"物质\"的唯一特性是什么？",
        "answer": "客观实在性。物质是标志客观实在的哲学范畴，这种客观实在是人通过感觉感知的，它不依赖于我们的感觉而存在。",
        "analysis": "考察马哲唯物论核心概念。物质的唯一特性是客观实在性，不是运动、不是可知性。"
    },
    {
        "question": "英语长难句分析：指出以下句子的主干结构\n'The researchers, who had spent three years collecting data from over 200 universities, finally published their findings in a leading journal.'",
        "answer": "主干：The researchers published their findings. 其中who引导的定语从句修饰researchers，from over 200 universities是地点状语，in a leading journal是方式/地点状语。",
        "analysis": "长难句核心是找主干（主谓宾），把定语从句、插入语、状语先剥离。"
    },
    {
        "question": "数学：求函数 f(x) = x³ - 3x 的极值。",
        "answer": "f'(x) = 3x² - 3 = 0，得 x = ±1。f''(x) = 6x。x=1时f''=6>0为极小值f(1)=-2；x=-1时f''=-6<0为极大值f(-1)=2。",
        "analysis": "三步：求导找驻点→二阶导判断凹凸→代回求极值。注意区分极大/极小。"
    },
    {
        "question": "操作系统：什么是死锁？产生死锁的四个必要条件是什么？",
        "answer": "死锁是多个进程因竞争资源而造成的僵局。四个必要条件：互斥、占有且等待、不可剥夺、循环等待。",
        "analysis": "死锁四条件是高频考点，必须全部答出，且要理解每个条件的含义。"
    },
    {
        "question": "计算机网络：TCP 三次握手的过程是什么？为什么需要三次而不是两次？",
        "answer": "第一次：客户端发SYN；第二次：服务端回SYN+ACK；第三次：客户端发ACK。三次是为了确认双方的收发能力都正常，防止已失效的连接请求突然传到服务端造成错误。",
        "analysis": "三次握手是考研408必考点，要能画时序图并解释为什么不是两次。"
    }
]

# ---------- 请求校验 ----------
def json_object():
    """只接受 JSON 对象，避免缺失请求体或类型错误导致 500。"""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


# ---------- 文件文本提取 ----------
def _decode_text(raw):
    """按常见中文编码顺序解码文本文件，保证 UTF-8 / GBK 内容都能正确读取。"""
    for encoding in ('utf-8-sig', 'utf-8', 'gb18030', 'gbk', 'latin-1'):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode('utf-8', errors='replace')


def _extract_pdf_text(raw):
    """从 PDF 二进制中提取纯文本。返回 (text, error)，error 为 None 表示成功。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None, '未安装 pypdf，无法解析 PDF（请先执行 pip install pypdf）'
    try:
        reader = PdfReader(io.BytesIO(raw))
        pages = [(page.extract_text() or '') for page in reader.pages]
        text = '\n'.join(pages).strip()
        if not text:
            return None, 'PDF 中没有可提取的文字（可能是扫描件，需要 OCR）'
        return text, None
    except Exception as exc:  # noqa: BLE001 - 解析失败统一回退为可读错误
        return None, f'PDF 解析失败：{exc}'


def extract_file_text(file_storage):
    """根据上传文件扩展名提取文本。返回 (text, error)。"""
    filename = file_storage.filename or ''
    ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
    if ext not in ALLOWED_EXTENSIONS:
        return None, '仅支持 TXT / MD / PDF 文件'

    raw = file_storage.read()
    if len(raw) > MAX_FILE_SIZE:
        return None, '文件不能超过 10MB'

    if ext in ('txt', 'md'):
        return _decode_text(raw), None
    return _extract_pdf_text(raw)


# ---------- 规则评分（无 AI 时的兜底）----------
def grade_by_rules(user_answer, ref_answer):
    """根据回答长度与关键词匹配给出演示评分，返回 (score, feedback)。"""
    score = 0
    feedback_parts = []
    if len(user_answer) >= 10:
        score += 30
        feedback_parts.append('回答有一定内容')
    else:
        feedback_parts.append('回答过短，建议展开论述')

    key_terms = [word for word in ref_answer.split('。')[0].split() if len(word) >= 2]
    matched = sum(1 for term in key_terms if term in user_answer)
    score += min(50, matched * 15)

    if score >= 60:
        score += 20
        feedback_parts.append('核心知识点覆盖较好')
    else:
        feedback_parts.append('建议对照参考答案补充关键点')

    return score, '；'.join(feedback_parts)


# ---------- 路由 ----------
@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/material', methods=['POST'])
def save_material():
    data = json_object()
    if data is None:
        return jsonify({'ok': False, 'msg': '请求体必须是 JSON 对象'}), 400

    title = str(data.get('title') or '未命名资料').strip() or '未命名资料'
    content = str(data.get('content') or '').strip()
    if len(title) > 200:
        return jsonify({'ok': False, 'msg': '资料标题不能超过 200 个字符'}), 400
    if len(content) > 200000:
        return jsonify({'ok': False, 'msg': '单份资料不能超过 200000 个字符'}), 400

    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        cursor = conn.execute(
            'INSERT INTO materials (title, content, created_at) VALUES (?,?,?)',
            (title, content, datetime.now().isoformat())
        )
        material_id = cursor.lastrowid
    return jsonify({'ok': True, 'material_id': material_id})


@app.route('/api/upload', methods=['POST'])
def upload_material():
    """上传 TXT / MD / PDF 文件，提取文本后存入资料库。"""
    if 'file' not in request.files:
        return jsonify({'ok': False, 'msg': '请选择要上传的文件'}), 400
    file = request.files['file']
    if not file or not file.filename:
        return jsonify({'ok': False, 'msg': '请选择要上传的文件'}), 400

    title = (request.form.get('title') or '').strip()
    if not title:
        title = os.path.splitext(os.path.basename(file.filename))[0] or '未命名资料'
    if len(title) > 200:
        return jsonify({'ok': False, 'msg': '资料标题不能超过 200 个字符'}), 400

    content, error = extract_file_text(file)
    if error:
        return jsonify({'ok': False, 'msg': error}), 400
    content = content.strip()
    if not content:
        return jsonify({'ok': False, 'msg': '文件中没有可用的文本内容'}), 400
    if len(content) > MAX_MATERIAL_CHARS:
        return jsonify({'ok': False, 'msg': f'单份资料不能超过 {MAX_MATERIAL_CHARS} 个字符'}), 400

    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        cursor = conn.execute(
            'INSERT INTO materials (title, content, created_at) VALUES (?,?,?)',
            (title, content, datetime.now().isoformat())
        )
        material_id = cursor.lastrowid

    return jsonify({
        'ok': True,
        'material_id': material_id,
        'title': title,
        'char_count': len(content),
        'preview': content[:200],
    })


@app.route('/api/generate_questions', methods=['POST'])
def generate_questions():
    """根据资料生成题目：配置了 AI 时调用大模型，否则回退到内置示例题库。"""
    data = json_object()
    if data is None:
        return jsonify({'ok': False, 'msg': '请求体必须是 JSON 对象'}), 400
    material_id = data.get('material_id')
    if not positive_int(material_id):
        return jsonify({'ok': False, 'msg': 'material_id 必须是正整数'}), 400

    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        material = conn.execute(
            'SELECT id, title, content FROM materials WHERE id=?', (material_id,)
        ).fetchone()
        if not material:
            return jsonify({'ok': False, 'msg': '资料不存在'}), 404

        _, title, content = material

        questions = None
        source = 'mock'
        if ai_client.is_available():
            try:
                questions = ai_client.generate_questions(title, content)
                source = 'ai'
            except Exception:  # noqa: BLE001 - AI 失败静默回退到本地题库
                questions = None
        if not questions:
            questions = [dict(question) for question in MOCK_QUESTIONS]
            source = 'mock'

        saved_questions = []
        for question in questions:
            cursor = conn.execute(
                'INSERT INTO questions (material_id, question, answer, analysis, created_at) VALUES (?,?,?,?,?)',
                (material_id, question['question'], question['answer'], question['analysis'], datetime.now().isoformat())
            )
            saved_questions.append({'id': cursor.lastrowid, **question})

    return jsonify({
        'ok': True,
        'questions': saved_questions,
        'count': len(saved_questions),
        'source': source,
    })


@app.route('/api/answer', methods=['POST'])
def submit_answer():
    data = json_object()
    if data is None:
        return jsonify({'ok': False, 'msg': '请求体必须是 JSON 对象'}), 400
    question_id = data.get('question_id')
    user_answer = str(data.get('user_answer') or '').strip()
    if not positive_int(question_id):
        return jsonify({'ok': False, 'msg': 'question_id 必须是正整数'}), 400
    if not user_answer:
        return jsonify({'ok': False, 'msg': '答案不能为空'}), 400
    if len(user_answer) > 20000:
        return jsonify({'ok': False, 'msg': '答案不能超过 20000 个字符'}), 400

    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        row = conn.execute(
            'SELECT question, answer, analysis FROM questions WHERE id=?', (question_id,)
        ).fetchone()
        if not row:
            return jsonify({'ok': False, 'msg': '题目不存在'}), 404

        question, ref_answer, analysis = row

        # 先按规则评分作为兜底；配置了 AI 时进行真实语义批改
        score, feedback = grade_by_rules(user_answer, ref_answer)
        source = 'rule'
        if ai_client.is_available():
            try:
                result = ai_client.grade_answer(question, ref_answer, analysis, user_answer)
                score = result['score']
                feedback = result['feedback']
                source = 'ai'
            except Exception:  # noqa: BLE001 - AI 失败保留规则评分结果
                source = 'rule'

        conn.execute(
            'INSERT INTO answers (question_id, user_answer, score, feedback, created_at) VALUES (?,?,?,?,?)',
            (question_id, user_answer, score, feedback, datetime.now().isoformat())
        )

    return jsonify({
        'ok': True,
        'question_id': question_id,
        'score': score,
        'reference': ref_answer,
        'analysis': analysis,
        'feedback': feedback,
        'source': source
    })


@app.route('/api/stats')
def stats():
    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        total_q = conn.execute('SELECT COUNT(*) FROM questions').fetchone()[0]
        total_a = conn.execute('SELECT COUNT(*) FROM answers').fetchone()[0]
        avg = conn.execute('SELECT AVG(score) FROM answers').fetchone()[0] or 0
    return jsonify({'total_questions': total_q, 'total_answers': total_a, 'avg_score': round(avg, 1)})


@app.route('/api/status')
def status():
    """返回 AI 配置状态，供前端展示当前是 AI 模式还是演示模式。"""
    return jsonify({
        'ai_available': ai_client.is_available(),
        'ai_model': ai_client.model_name(),
    })


if __name__ == '__main__':
    init_db()
    print('=' * 50)
    print('  研途搭子 - AI 考研复习智能体')
    print('  Team AAA')
    print('  访问 http://127.0.0.1:5000')
    print('=' * 50)
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1', host='127.0.0.1', port=5000)
