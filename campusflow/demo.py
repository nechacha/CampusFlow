from werkzeug.security import generate_password_hash
from .db import get_db, now_iso


def seed_demo():
    db=get_db()
    if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
        return False
    seeds=[
        ('Администратор системы','admin@campusflow.local','admin1234','admin',''),
        ('Анна Смирнова','teacher@campusflow.local','teacher1234','teacher',''),
        ('Иван Петров','student@campusflow.local','student1234','student','П-33'),
        ('Мария Иванова','student2@campusflow.local','student1234','student','П-33'),
    ]
    ids={}
    for name,email,pw,role,group in seeds:
        cur=db.execute('''INSERT INTO users(full_name,email,password_hash,role,study_group,created_at)
            VALUES(?,?,?,?,?,?)''',(name,email,generate_password_hash(pw),role,group,now_iso()))
        ids[email]=cur.lastrowid
    teacher=ids['teacher@campusflow.local']; student=ids['student@campusflow.local']; student2=ids['student2@campusflow.local']
    c1=db.execute('''INSERT INTO courses(title,code,description,teacher_id,created_at) VALUES(?,?,?,?,?)''',
        ('Программирование на Python','PY101','Основы Python, структуры данных, работа с файлами и проектирование приложений.',teacher,now_iso())).lastrowid
    c2=db.execute('''INSERT INTO courses(title,code,description,teacher_id,created_at) VALUES(?,?,?,?,?)''',
        ('Базы данных','DB202','Реляционная модель, SQL-запросы, нормализация и проектирование схем.',teacher,now_iso())).lastrowid
    for cid in (c1,c2):
        for sid in (student,student2):
            db.execute('INSERT INTO enrollments(course_id,student_id,enrolled_at) VALUES(?,?,?)',(cid,sid,now_iso()))
    a1=db.execute('''INSERT INTO assignments(course_id,title,description,deadline,max_points,created_at)
        VALUES(?,?,?,?,?,?)''',(c1,'Лабораторная работа: обработка данных',
        'Разработайте программу для чтения CSV-файла, проверки записей и формирования сводного отчёта.',
        '2027-01-20',100,now_iso())).lastrowid
    db.execute('''INSERT INTO assignments(course_id,title,description,deadline,max_points,created_at)
        VALUES(?,?,?,?,?,?)''',(c2,'Практика SQL: агрегатные запросы',
        'Составьте запросы с GROUP BY, HAVING и агрегатными функциями.','2027-01-25',50,now_iso()))
    db.execute('''INSERT INTO submissions(assignment_id,student_id,answer_text,submitted_at,score,feedback,graded_at)
        VALUES(?,?,?,?,?,?,?)''',(a1,student,'Решение подготовлено. Файл приложен в учебную систему.',now_iso(),88,
        'Корректное решение. Добавьте обработку пустых строк.',now_iso()))
    db.execute('''INSERT INTO announcements(course_id,title,body,author_id,created_at) VALUES(?,?,?,?,?)''',
        (c1,'Добро пожаловать на курс','В этом разделе публикуются задания, сроки и комментарии по лабораторным работам.',teacher,now_iso()))
    db.execute('''INSERT INTO announcements(course_id,title,body,author_id,created_at) VALUES(NULL,?,?,?,?)''',
        ('Демонстрационная среда','Это тестовые данные. Перед реальным использованием создайте собственные учётные записи и смените пароли.',ids['admin@campusflow.local'],now_iso()))
    db.commit()
    return True


def register_cli(app):
    @app.cli.command('seed-demo')
    def seed_demo_command():
        """Создать демонстрационные учётные записи, курсы и задания."""
        if seed_demo():
            print('Демонстрационные данные добавлены.')
            print('Администратор: admin@campusflow.local / admin1234')
            print('Преподаватель: teacher@campusflow.local / teacher1234')
            print('Студент: student@campusflow.local / student1234')
        else:
            print('База не пустая: демонстрационные данные не изменялись.')
