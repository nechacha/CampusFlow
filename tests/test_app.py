import tempfile
import unittest
from pathlib import Path
from campusflow import create_app
from campusflow.db import get_db, now_iso
from campusflow.security import hash_password

class CampusFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.app=create_app({'TESTING':True,'SECRET_KEY':'test-key','DATABASE':str(Path(self.temp.name)/'test.sqlite')})
        self.client=self.app.test_client()
        with self.app.app_context():
            db=get_db()
            self.admin=self.add_user(db,'Admin','admin@test.local','admin')
            self.teacher=self.add_user(db,'Teacher','teacher@test.local','teacher')
            self.student=self.add_user(db,'Student','student@test.local','student')
            self.course=db.execute('INSERT INTO courses(title,code,teacher_id,created_at) VALUES(?,?,?,?)',
                                   ('Python','PY101',self.teacher,now_iso())).lastrowid
            db.execute('INSERT INTO enrollments(course_id,student_id,enrolled_at) VALUES(?,?,?)',
                       (self.course,self.student,now_iso()))
            self.assignment=db.execute('''INSERT INTO assignments(course_id,title,deadline,max_points,created_at)
                VALUES(?,?,?,?,?)''',(self.course,'Lab 1','2027-01-20',100,now_iso())).lastrowid
            db.commit()
    def tearDown(self): self.temp.cleanup()
    @staticmethod
    def add_user(db,name,email,role):
        return db.execute('''INSERT INTO users(full_name,email,password_hash,role,study_group,created_at)
            VALUES(?,?,?,?,?,?)''',(name,email,hash_password('password123'),role,'P-33',now_iso())).lastrowid
    def login(self,email):
        return self.client.post('/login',data={'email':email,'password':'password123'},follow_redirects=True)
    def test_login_dashboard(self):
        r=self.login('student@test.local'); self.assertEqual(r.status_code,200); self.assertIn(b'CampusFlow',r.data)
    def test_student_submits_assignment(self):
        self.login('student@test.local')
        r=self.client.post(f'/assignments/{self.assignment}',data={'answer_text':'Solution text'},follow_redirects=True)
        self.assertEqual(r.status_code,200)
        with self.app.app_context():
            row=get_db().execute('SELECT answer_text FROM submissions WHERE assignment_id=? AND student_id=?',
                                 (self.assignment,self.student)).fetchone()
            self.assertEqual(row['answer_text'],'Solution text')
    def test_teacher_grades_submission(self):
        with self.app.app_context():
            db=get_db()
            sid=db.execute('INSERT INTO submissions(assignment_id,student_id,answer_text,submitted_at) VALUES(?,?,?,?)',
                           (self.assignment,self.student,'Answer',now_iso())).lastrowid; db.commit()
        self.login('teacher@test.local')
        r=self.client.post(f'/submissions/{sid}/grade',data={'score':'87','feedback':'Good'},follow_redirects=True)
        self.assertEqual(r.status_code,200)
        with self.app.app_context():
            row=get_db().execute('SELECT score,feedback FROM submissions WHERE id=?',(sid,)).fetchone()
            self.assertEqual(row['score'],87); self.assertEqual(row['feedback'],'Good')
    def test_student_cannot_open_admin_page(self):
        self.login('student@test.local'); self.assertEqual(self.client.get('/users').status_code,403)
    def test_student_cannot_view_unenrolled_course(self):
        with self.app.app_context():
            db=get_db(); other=self.add_user(db,'Other','other@test.local','teacher')
            cid=db.execute('INSERT INTO courses(title,code,teacher_id,created_at) VALUES(?,?,?,?)',
                           ('Private','PRV1',other,now_iso())).lastrowid; db.commit()
        self.login('student@test.local'); self.assertEqual(self.client.get(f'/courses/{cid}').status_code,403)
    def test_api_overview(self):
        self.login('student@test.local'); r=self.client.get('/api/v1/overview')
        self.assertEqual(r.status_code,200); self.assertEqual(r.get_json()['courses'],1)
    def test_student_joins_course_by_code(self):
        with self.app.app_context():
            db=get_db(); sid=self.add_user(db,'Second','second@test.local','student'); db.commit()
        self.login('second@test.local'); r=self.client.post('/courses/join',data={'code':'PY101'})
        self.assertEqual(r.status_code,302)
        with self.app.app_context():
            self.assertEqual(get_db().execute('SELECT COUNT(*) FROM enrollments WHERE student_id=?',(sid,)).fetchone()[0],1)

if __name__=='__main__': unittest.main()
