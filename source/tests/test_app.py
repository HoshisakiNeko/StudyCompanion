import io
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

SOURCE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_DIR))
import app as study_app  # noqa: E402

AI_ENV_KEYS = ('AI_API_KEY', 'AI_BASE_URL', 'AI_MODEL', 'AI_TIMEOUT')


def make_pdf(text):
    """构造一个含文本的最小合法 PDF，用于测试 PDF 上传与文本提取。"""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
         b"/Resources << /Font << /F1 5 0 R >> >> >>"),
        b"",  # 4 0 obj：稍后填充 stream
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    stream = ("BT /F1 18 Tf 72 720 Td (%s) Tj ET" % text).encode("latin-1")
    objects[3] = b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += ("%d 0 obj\n" % i).encode("ascii") + obj + b"\nendobj\n"
    xref_pos = len(out)
    out += ("xref\n0 %d\n" % (len(objects) + 1)).encode("ascii")
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += ("%010d 00000 n \n" % offset).encode("ascii")
    out += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref_pos)).encode("ascii")
    return bytes(out)


class StudyCompanionTestCase(unittest.TestCase):
    def setUp(self):
        # 测试默认关闭 AI，保证回退逻辑可复现
        self._saved_env = {key: os.environ.pop(key, None) for key in AI_ENV_KEYS}
        self.temp_dir = tempfile.TemporaryDirectory()
        study_app.DB_PATH = str(Path(self.temp_dir.name) / 'test.db')
        study_app.init_db()
        study_app.app.config.update(TESTING=True)
        self.client = study_app.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()
        for key, value in self._saved_env.items():
            if value is not None:
                os.environ[key] = value

    def create_material(self, title='操作系统', content='死锁与进程同步'):
        response = self.client.post('/api/material', json={'title': title, 'content': content})
        self.assertEqual(response.status_code, 200)
        return response.get_json()['material_id']

    def generate(self, material_id):
        response = self.client.post('/api/generate_questions', json={'material_id': material_id})
        self.assertEqual(response.status_code, 200)
        return response.get_json()['questions']

    # ---------- 首页与资料保存 ----------
    def test_index_and_empty_stats(self):
        index = self.client.get('/')
        self.assertEqual(index.status_code, 200)
        self.assertIn('研途搭子', index.get_data(as_text=True))
        stats = self.client.get('/api/stats').get_json()
        self.assertEqual(stats, {'total_questions': 0, 'total_answers': 0, 'avg_score': 0})

    def test_status_reports_ai_unavailable_without_key(self):
        data = self.client.get('/api/status').get_json()
        self.assertFalse(data['ai_available'])
        self.assertIn('ai_model', data)

    def test_material_uses_default_title_and_persists_content(self):
        material_id = self.create_material(title='', content='TCP 三次握手')
        self.assertIsInstance(material_id, int)
        with closing(sqlite3.connect(study_app.DB_PATH)) as conn, conn:
            row = conn.execute('SELECT title, content FROM materials WHERE id=?', (material_id,)).fetchone()
        self.assertEqual(row, ('未命名资料', 'TCP 三次握手'))

    def test_material_rejects_invalid_json_and_long_title(self):
        invalid = self.client.post('/api/material', data='not-json', content_type='application/json')
        self.assertEqual(invalid.status_code, 400)
        long_title = self.client.post('/api/material', json={'title': '长' * 201})
        self.assertEqual(long_title.status_code, 400)

    # ---------- 文件上传 ----------
    def test_upload_txt_extracts_and_persists_content(self):
        response = self.client.post('/api/upload', data={
            'file': (io.BytesIO('TCP 三次握手：SYN、SYN+ACK、ACK。'.encode('utf-8')), '网络.txt'),
        }, content_type='multipart/form-data')
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(data['ok'])
        self.assertIn('TCP', data['preview'])
        self.assertEqual(data['title'], '网络')
        with closing(sqlite3.connect(study_app.DB_PATH)) as conn, conn:
            row = conn.execute('SELECT title, content FROM materials WHERE id=?', (data['material_id'],)).fetchone()
        self.assertIn('三次握手', row[1])

    def test_upload_md_uses_provided_title(self):
        response = self.client.post('/api/upload', data={
            'file': (io.BytesIO('# 树\n\n二叉树先序遍历'.encode('utf-8')), 'notes.md'),
            'title': '数据结构笔记',
        }, content_type='multipart/form-data')
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['title'], '数据结构笔记')
        self.assertIn('先序遍历', data['preview'])

    def test_upload_pdf_extracts_text(self):
        pdf_bytes = make_pdf('Deadlock occurs when processes wait for each other')
        response = self.client.post('/api/upload', data={
            'file': (io.BytesIO(pdf_bytes), 'os.pdf'),
        }, content_type='multipart/form-data')
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(data['ok'])
        self.assertIn('Deadlock', data['preview'])

    def test_upload_rejects_unsupported_extension(self):
        response = self.client.post('/api/upload', data={
            'file': (io.BytesIO(b'plain text'), 'note.docx'),
        }, content_type='multipart/form-data')
        data = response.get_json()
        self.assertEqual(response.status_code, 400)
        self.assertFalse(data['ok'])
        self.assertIn('仅支持', data['msg'])

    def test_upload_requires_file(self):
        response = self.client.post('/api/upload', data={}, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()['ok'])

    # ---------- 题目生成 ----------
    def test_generate_validates_material_id(self):
        for invalid_id in [None, 0, -1, True, '1']:
            with self.subTest(invalid_id=invalid_id):
                response = self.client.post('/api/generate_questions', json={'material_id': invalid_id})
                self.assertEqual(response.status_code, 400)

    def test_generate_returns_404_for_missing_material(self):
        response = self.client.post('/api/generate_questions', json={'material_id': 999})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.get_json()['ok'])

    def test_generate_returns_five_questions_with_real_ids(self):
        material_id = self.create_material()
        questions = self.generate(material_id)
        self.assertEqual(len(questions), 5)
        ids = [question['id'] for question in questions]
        self.assertEqual(len(set(ids)), 5)
        self.assertTrue(all(isinstance(question_id, int) for question_id in ids))

    def test_generate_uses_ai_when_available(self):
        material_id = self.create_material(title='AI', content='机器学习的定义')
        ai_questions = [
            {'question': '什么是机器学习？', 'answer': '从数据中学习规律', 'analysis': '概念题'},
            {'question': '监督学习与无监督学习区别？', 'answer': '是否有标签', 'analysis': '对比题'},
        ]
        with mock.patch.object(study_app.ai_client, 'is_available', return_value=True), \
             mock.patch.object(study_app.ai_client, 'generate_questions', return_value=ai_questions) as gen:
            response = self.client.post('/api/generate_questions', json={'material_id': material_id})
            data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['source'], 'ai')
        self.assertEqual(len(data['questions']), 2)
        gen.assert_called_once_with('AI', '机器学习的定义')

    def test_generate_falls_back_to_mock_when_ai_fails(self):
        material_id = self.create_material()
        with mock.patch.object(study_app.ai_client, 'is_available', return_value=True), \
             mock.patch.object(study_app.ai_client, 'generate_questions', side_effect=RuntimeError('boom')):
            response = self.client.post('/api/generate_questions', json={'material_id': material_id})
            data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['source'], 'mock')
        self.assertEqual(len(data['questions']), 5)

    # ---------- 作答与批改 ----------
    def test_second_generation_uses_new_ids_for_answers(self):
        self.generate(self.create_material(title='第一轮'))
        second_round = self.generate(self.create_material(title='第二轮'))
        question_id = second_round[0]['id']
        self.assertGreater(question_id, 5)
        response = self.client.post('/api/answer', json={
            'question_id': question_id,
            'user_answer': '物质的唯一特性是客观实在性，这是马克思主义唯物论的基本观点。'
        })
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['question_id'], question_id)
        self.assertIn('客观实在性', data['reference'])

    def test_answer_rejects_empty_and_invalid_question_id(self):
        empty = self.client.post('/api/answer', json={'question_id': 1, 'user_answer': '  '})
        self.assertEqual(empty.status_code, 400)
        invalid = self.client.post('/api/answer', json={'question_id': True, 'user_answer': '有效答案'})
        self.assertEqual(invalid.status_code, 400)

    def test_answer_returns_404_for_missing_question(self):
        response = self.client.post('/api/answer', json={'question_id': 999, 'user_answer': '有效答案'})
        self.assertEqual(response.status_code, 404)

    def test_valid_answer_is_persisted_with_result(self):
        question = self.generate(self.create_material())[0]
        response = self.client.post('/api/answer', json={
            'question_id': question['id'],
            'user_answer': '客观实在性是物质的唯一特性，它不依赖于人的感觉和意识。'
        })
        data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertIn('score', data)
        self.assertIn('feedback', data)
        self.assertEqual(data['source'], 'rule')
        with closing(sqlite3.connect(study_app.DB_PATH)) as conn, conn:
            saved = conn.execute('SELECT question_id, user_answer FROM answers').fetchone()
        self.assertEqual(saved, (question['id'], '客观实在性是物质的唯一特性，它不依赖于人的感觉和意识。'))

    def test_answer_uses_ai_grading_when_available(self):
        question = self.generate(self.create_material())[0]
        with mock.patch.object(study_app.ai_client, 'is_available', return_value=True), \
             mock.patch.object(study_app.ai_client, 'grade_answer',
                               return_value={'score': 88, 'feedback': '语义完整，覆盖核心考点'}) as grade:
            response = self.client.post('/api/answer', json={
                'question_id': question['id'],
                'user_answer': '死锁是进程相互等待造成的僵局。'
            })
            data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['score'], 88)
        self.assertEqual(data['source'], 'ai')
        self.assertIn('语义完整', data['feedback'])
        self.assertTrue(grade.called)

    def test_answer_falls_back_to_rules_when_ai_fails(self):
        question = self.generate(self.create_material())[0]
        with mock.patch.object(study_app.ai_client, 'is_available', return_value=True), \
             mock.patch.object(study_app.ai_client, 'grade_answer', side_effect=RuntimeError('boom')):
            response = self.client.post('/api/answer', json={
                'question_id': question['id'],
                'user_answer': '客观实在性是物质的唯一特性。'
            })
            data = response.get_json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data['source'], 'rule')
        self.assertIn('score', data)
        self.assertIn('feedback', data)

    # ---------- 统计 ----------
    def test_stats_reflect_generated_questions_and_answers(self):
        questions = self.generate(self.create_material())
        self.client.post('/api/answer', json={'question_id': questions[0]['id'], 'user_answer': '短'})
        self.client.post('/api/answer', json={
            'question_id': questions[1]['id'],
            'user_answer': '这里是一段长度超过十个字符的完整回答，用于测试统计接口。'
        })
        stats = self.client.get('/api/stats').get_json()
        self.assertEqual(stats['total_questions'], 5)
        self.assertEqual(stats['total_answers'], 2)
        self.assertEqual(stats['avg_score'], 15.0)


if __name__ == '__main__':
    unittest.main()
