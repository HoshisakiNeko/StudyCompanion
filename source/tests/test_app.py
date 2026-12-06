import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

SOURCE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE_DIR))
import app as study_app  # noqa: E402


class StudyCompanionTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        study_app.DB_PATH = str(Path(self.temp_dir.name) / 'test.db')
        study_app.init_db()
        study_app.app.config.update(TESTING=True)
        self.client = study_app.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_material(self, title='操作系统', content='死锁与进程同步'):
        response = self.client.post('/api/material', json={'title': title, 'content': content})
        self.assertEqual(response.status_code, 200)
        return response.get_json()['material_id']

    def generate(self, material_id):
        response = self.client.post('/api/generate_questions', json={'material_id': material_id})
        self.assertEqual(response.status_code, 200)
        return response.get_json()['questions']

    def test_index_and_empty_stats(self):
        index = self.client.get('/')
        self.assertEqual(index.status_code, 200)
        self.assertIn('研途搭子', index.get_data(as_text=True))
        stats = self.client.get('/api/stats').get_json()
        self.assertEqual(stats, {'total_questions': 0, 'total_answers': 0, 'avg_score': 0})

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
        with closing(sqlite3.connect(study_app.DB_PATH)) as conn, conn:
            saved = conn.execute('SELECT question_id, user_answer FROM answers').fetchone()
        self.assertEqual(saved, (question['id'], '客观实在性是物质的唯一特性，它不依赖于人的感觉和意识。'))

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
