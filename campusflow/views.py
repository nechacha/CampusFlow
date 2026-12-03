import csv
import io
import re
from datetime import date
from flask import Blueprint, abort, flash, g, jsonify, make_response, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash
from .db import get_db, log_action, now_iso
from .security import login_required, roles_required

main_bp = Blueprint('main', __name__)


def course_access(course_id):
    db = get_db()
    course = db.execute('''SELECT c.*,u.full_name teacher_name FROM courses c
                          JOIN users u ON u.id=c.teacher_id WHERE c.id=?''', (course_id,)).fetchone()
    if course is None:
        abort(404)
    role = g.user['role']
    if role == 'admin' or (role == 'teacher' and course['teacher_id'] == g.user['id']):
        return course
    if role == 'student' and db.execute(
        'SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?',
        (course_id, g.user['id'])).fetchone():
        return course
    abort(403)


def visible_courses():
    db = get_db()
    if g.user['role'] == 'admin':
        sql = '''SELECT c.*,u.full_name teacher_name FROM courses c
                 JOIN users u ON u.id=c.teacher_id ORDER BY c.title'''
        return db.execute(sql).fetchall()
    if g.user['role'] == 'teacher':
        return db.execute('''SELECT c.*,u.full_name teacher_name FROM courses c
            JOIN users u ON u.id=c.teacher_id WHERE c.teacher_id=? ORDER BY c.title''',
            (g.user['id'],)).fetchall()
    return db.execute('''SELECT c.*,u.full_name teacher_name FROM courses c
        JOIN users u ON u.id=c.teacher_id JOIN enrollments e ON e.course_id=c.id
        WHERE e.student_id=? ORDER BY c.title''', (g.user['id'],)).fetchall()


@main_bp.route('/')
@login_required
def dashboard():
    db, user, today = get_db(), g.user, date.today().isoformat()
    if user['role'] == 'student':
        metrics = {
            'courses': db.execute('SELECT COUNT(*) FROM enrollments WHERE student_id=?', (user['id'],)).fetchone()[0],
            'active': db.execute('''SELECT COUNT(*) FROM assignments a JOIN enrollments e ON e.course_id=a.course_id
                LEFT JOIN submissions s ON s.assignment_id=a.id AND s.student_id=e.student_id
                WHERE e.student_id=? AND s.id IS NULL''', (user['id'],)).fetchone()[0],
            'graded': db.execute('SELECT COUNT(*) FROM submissions WHERE student_id=? AND score IS NOT NULL', (user['id'],)).fetchone()[0],
            'average': db.execute('SELECT ROUND(AVG(score),1) FROM submissions WHERE student_id=? AND score IS NOT NULL', (user['id'],)).fetchone()[0] or 0,
        }
        upcoming = db.execute('''SELECT a.*,c.title course_title,s.id submission_id FROM assignments a
            JOIN courses c ON c.id=a.course_id JOIN enrollments e ON e.course_id=c.id
            LEFT JOIN submissions s ON s.assignment_id=a.id AND s.student_id=e.student_id
            WHERE e.student_id=? AND a.deadline>=? ORDER BY a.deadline LIMIT 6''', (user['id'], today)).fetchall()
        announcements = db.execute('''SELECT n.*,u.full_name author_name,c.title course_title
            FROM announcements n JOIN users u ON u.id=n.author_id LEFT JOIN courses c ON c.id=n.course_id
            WHERE n.course_id IS NULL OR n.course_id IN (SELECT course_id FROM enrollments WHERE student_id=?)
            ORDER BY n.created_at DESC LIMIT 6''', (user['id'],)).fetchall()
    else:
        cond = '' if user['role'] == 'admin' else ' WHERE teacher_id=?'
        args = () if user['role'] == 'admin' else (user['id'],)
        metrics = {
            'courses': db.execute('SELECT COUNT(*) FROM courses' + cond, args).fetchone()[0],
            'students': db.execute('''SELECT COUNT(DISTINCT e.student_id) FROM enrollments e
                JOIN courses c ON c.id=e.course_id''' + ('' if user['role']=='admin' else ' WHERE c.teacher_id=?'),
                () if user['role']=='admin' else (user['id'],)).fetchone()[0],
            'assignments': db.execute('''SELECT COUNT(*) FROM assignments a JOIN courses c ON c.id=a.course_id'''
                + ('' if user['role']=='admin' else ' WHERE c.teacher_id=?'),
                () if user['role']=='admin' else (user['id'],)).fetchone()[0],
            'ungraded': db.execute('''SELECT COUNT(*) FROM submissions s JOIN assignments a ON a.id=s.assignment_id
                JOIN courses c ON c.id=a.course_id WHERE s.score IS NULL'''
                + ('' if user['role']=='admin' else ' AND c.teacher_id=?'),
                () if user['role']=='admin' else (user['id'],)).fetchone()[0],
        }
        upcoming = db.execute('''SELECT a.*,c.title course_title FROM assignments a JOIN courses c ON c.id=a.course_id
            WHERE a.deadline>=?''' + ('' if user['role']=='admin' else ' AND c.teacher_id=?') +
            ' ORDER BY a.deadline LIMIT 6', (today,) if user['role']=='admin' else (today,user['id'])).fetchall()
        announcements = db.execute('''SELECT n.*,u.full_name author_name,c.title course_title
            FROM announcements n JOIN users u ON u.id=n.author_id LEFT JOIN courses c ON c.id=n.course_id
            ORDER BY n.created_at DESC LIMIT 6''').fetchall()
    return render_template('dashboard.html', metrics=metrics, upcoming=upcoming, announcements=announcements)


@main_bp.route('/courses')
@login_required
def courses():
    available = []
    if g.user['role'] == 'student':
        available = get_db().execute('''SELECT c.*,u.full_name teacher_name FROM courses c JOIN users u ON u.id=c.teacher_id
            WHERE c.id NOT IN (SELECT course_id FROM enrollments WHERE student_id=?) ORDER BY c.title''',
            (g.user['id'],)).fetchall()
    return render_template('courses.html', courses=visible_courses(), available=available)


@main_bp.route('/courses/create', methods=('POST',))
@roles_required('admin','teacher')
def create_course():
    title = request.form.get('title','').strip()
    code = request.form.get('code','').strip().upper()
    description = request.form.get('description','').strip()
    if not title or not re.fullmatch(r'[A-Z0-9_-]{3,16}', code):
        flash('Укажите название и корректный код курса (3–16 символов A–Z, цифры, дефис).', 'danger')
        return redirect(url_for('main.courses'))
    teacher_id = g.user['id']
    db = get_db()
    if g.user['role'] == 'admin' and request.form.get('teacher_id','').strip():
        teacher_id = request.form.get('teacher_id', type=int)
        if not db.execute("SELECT id FROM users WHERE id=? AND role='teacher'", (teacher_id,)).fetchone():
            flash('Преподаватель с таким ID не найден.', 'danger')
            return redirect(url_for('main.courses'))
    try:
        cur = db.execute('INSERT INTO courses(title,code,description,teacher_id,created_at) VALUES(?,?,?,?,?)',
                         (title,code,description,teacher_id,now_iso()))
        db.commit()
        log_action(g.user['id'],'create','course',cur.lastrowid)
        flash('Курс создан.', 'success')
    except Exception:
        db.rollback()
        flash('Не удалось создать курс. Возможно, такой код уже используется.', 'danger')
    return redirect(url_for('main.courses'))


@main_bp.route('/courses/join', methods=('POST',))
@roles_required('student')
def join_course():
    code = request.form.get('code','').strip().upper()
    db = get_db()
    course = db.execute('SELECT id FROM courses WHERE code=?', (code,)).fetchone()
    if not course:
        flash('Курс с таким кодом не найден.', 'danger')
    else:
        try:
            db.execute('INSERT INTO enrollments(course_id,student_id,enrolled_at) VALUES(?,?,?)',
                       (course['id'],g.user['id'],now_iso()))
            db.commit()
            log_action(g.user['id'],'join','course',course['id'])
            flash('Вы записаны на курс.', 'success')
        except Exception:
            db.rollback()
            flash('Вы уже записаны на этот курс.', 'warning')
    return redirect(url_for('main.courses'))


@main_bp.route('/courses/<int:course_id>')
@login_required
def course_detail(course_id):
    course = course_access(course_id)
    db = get_db()
    assignments = db.execute('''SELECT a.*,s.id submission_id,s.score FROM assignments a
        LEFT JOIN submissions s ON s.assignment_id=a.id AND s.student_id=?
        WHERE a.course_id=? ORDER BY a.deadline''', (g.user['id'],course_id)).fetchall()
    students = db.execute('''SELECT u.id,u.full_name,u.email,u.study_group FROM enrollments e
        JOIN users u ON u.id=e.student_id WHERE e.course_id=? ORDER BY u.full_name''',(course_id,)).fetchall()
    announcements = db.execute('''SELECT n.*,u.full_name author_name FROM announcements n
        JOIN users u ON u.id=n.author_id WHERE n.course_id=? ORDER BY n.created_at DESC LIMIT 5''',
        (course_id,)).fetchall()
    return render_template('course_detail.html',course=course,assignments=assignments,
                           students=students,announcements=announcements)


@main_bp.route('/courses/<int:course_id>/assignments/create', methods=('POST',))
@roles_required('admin','teacher')
def create_assignment(course_id):
    course_access(course_id)
    title = request.form.get('title','').strip()
    description = request.form.get('description','').strip()
    deadline = request.form.get('deadline','').strip()
    points = request.form.get('max_points',type=int) or 100
    try:
        date.fromisoformat(deadline)
    except ValueError:
        flash('Укажите срок в формате ГГГГ-ММ-ДД.','danger')
        return redirect(url_for('main.course_detail',course_id=course_id))
    if not title or not 1 <= points <= 1000:
        flash('Проверьте название и максимальный балл (1–1000).','danger')
        return redirect(url_for('main.course_detail',course_id=course_id))
    db=get_db()
    cur=db.execute('''INSERT INTO assignments(course_id,title,description,deadline,max_points,created_at)
        VALUES(?,?,?,?,?,?)''',(course_id,title,description,deadline,points,now_iso()))
    db.commit()
    log_action(g.user['id'],'create','assignment',cur.lastrowid)
    flash('Задание опубликовано.','success')
    return redirect(url_for('main.course_detail',course_id=course_id))


@main_bp.route('/courses/<int:course_id>/announcements/create', methods=('POST',))
@roles_required('admin','teacher')
def create_announcement(course_id):
    course_access(course_id)
    title=request.form.get('title','').strip()
    body=request.form.get('body','').strip()
    if not title or not body:
        flash('Заполните заголовок и текст объявления.','danger')
    else:
        db=get_db()
        cur=db.execute('INSERT INTO announcements(course_id,title,body,author_id,created_at) VALUES(?,?,?,?,?)',
                       (course_id,title,body,g.user['id'],now_iso()))
        db.commit()
        log_action(g.user['id'],'create','announcement',cur.lastrowid)
        flash('Объявление опубликовано.','success')
    return redirect(url_for('main.course_detail',course_id=course_id))


@main_bp.route('/assignments')
@login_required
def assignments():
    db=get_db(); role=g.user['role']; search=request.args.get('q','').strip(); status=request.args.get('status','all')
    if role=='student':
        sql='''SELECT a.*,c.title course_title,s.id submission_id,s.score FROM assignments a
          JOIN courses c ON c.id=a.course_id JOIN enrollments e ON e.course_id=c.id
          LEFT JOIN submissions s ON s.assignment_id=a.id AND s.student_id=e.student_id WHERE e.student_id=?'''
        params=[g.user['id']]
    elif role=='teacher':
        sql='''SELECT a.*,c.title course_title,NULL submission_id,NULL score FROM assignments a
          JOIN courses c ON c.id=a.course_id WHERE c.teacher_id=?'''; params=[g.user['id']]
    else:
        sql='''SELECT a.*,c.title course_title,NULL submission_id,NULL score FROM assignments a
          JOIN courses c ON c.id=a.course_id WHERE 1=1'''; params=[]
    if search:
        sql+=' AND (a.title LIKE ? OR c.title LIKE ?)'; params.extend([f'%{search}%',f'%{search}%'])
    if role=='student' and status=='pending': sql+=' AND s.id IS NULL'
    if role=='student' and status=='submitted': sql+=' AND s.id IS NOT NULL'
    sql+=' ORDER BY a.deadline'
    rows=db.execute(sql,params).fetchall()
    return render_template('assignments.html',assignments=rows,status=status,search=search)


@main_bp.route('/assignments/<int:assignment_id>',methods=('GET','POST'))
@login_required
def assignment_detail(assignment_id):
    db=get_db()
    assignment=db.execute('''SELECT a.*,c.title course_title,c.id course_id FROM assignments a
        JOIN courses c ON c.id=a.course_id WHERE a.id=?''',(assignment_id,)).fetchone()
    if not assignment: abort(404)
    course_access(assignment['course_id'])
    if request.method=='POST':
        if g.user['role']!='student': abort(403)
        answer=request.form.get('answer_text','').strip()
        if not answer:
            flash('Введите текст ответа или ссылку на работу.','danger')
        else:
            old=db.execute('SELECT id FROM submissions WHERE assignment_id=? AND student_id=?',
                           (assignment_id,g.user['id'])).fetchone()
            if old:
                sid=old['id']
                db.execute('''UPDATE submissions SET answer_text=?,submitted_at=?,score=NULL,feedback='',graded_at=NULL
                    WHERE id=?''',(answer,now_iso(),sid))
                action='resubmit'
            else:
                cur=db.execute('''INSERT INTO submissions(assignment_id,student_id,answer_text,submitted_at)
                    VALUES(?,?,?,?)''',(assignment_id,g.user['id'],answer,now_iso()))
                sid=cur.lastrowid; action='submit'
            db.commit(); log_action(g.user['id'],action,'submission',sid)
            flash('Работа отправлена.','success')
        return redirect(url_for('main.assignment_detail',assignment_id=assignment_id))
    submission=None; submissions=[]
    if g.user['role']=='student':
        submission=db.execute('SELECT * FROM submissions WHERE assignment_id=? AND student_id=?',
                              (assignment_id,g.user['id'])).fetchone()
    else:
        submissions=db.execute('''SELECT s.*,u.full_name student_name,u.study_group FROM submissions s
            JOIN users u ON u.id=s.student_id WHERE s.assignment_id=? ORDER BY s.submitted_at DESC''',
            (assignment_id,)).fetchall()
    return render_template('assignment_detail.html',assignment=assignment,
                           submission=submission,submissions=submissions)


@main_bp.route('/submissions/<int:submission_id>/grade',methods=('POST',))
@roles_required('admin','teacher')
def grade_submission(submission_id):
    db=get_db()
    sub=db.execute('''SELECT s.*,a.max_points,a.course_id,a.id assignment_id FROM submissions s
        JOIN assignments a ON a.id=s.assignment_id WHERE s.id=?''',(submission_id,)).fetchone()
    if not sub: abort(404)
    course_access(sub['course_id'])
    score=request.form.get('score',type=float); feedback=request.form.get('feedback','').strip()
    if score is None or score<0 or score>sub['max_points']:
        flash(f'Балл должен быть в диапазоне от 0 до {sub["max_points"]}.','danger')
    else:
        db.execute('UPDATE submissions SET score=?,feedback=?,graded_at=? WHERE id=?',
                   (score,feedback,now_iso(),submission_id))
        db.commit(); log_action(g.user['id'],'grade','submission',submission_id)
        flash('Оценка сохранена.','success')
    return redirect(url_for('main.assignment_detail',assignment_id=sub['assignment_id']))


@main_bp.route('/courses/<int:course_id>/attendance',methods=('GET','POST'))
@login_required
def attendance(course_id):
    course=course_access(course_id); db=get_db()
    if request.method=='POST':
        if g.user['role'] not in ('admin','teacher'): abort(403)
        student_id=request.form.get('student_id',type=int); lesson_date=request.form.get('lesson_date','').strip()
        status=request.form.get('status',''); comment=request.form.get('comment','').strip()
        try: date.fromisoformat(lesson_date)
        except ValueError:
            flash('Проверьте дату занятия.','danger')
            return redirect(url_for('main.attendance',course_id=course_id))
        enrolled=db.execute('SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?',
                            (course_id,student_id)).fetchone()
        if not enrolled or status not in ('present','absent','late'):
            flash('Проверьте студента и статус посещения.','danger')
        else:
            db.execute('''INSERT INTO attendance(course_id,student_id,lesson_date,status,comment,marked_by)
                VALUES(?,?,?,?,?,?) ON CONFLICT(course_id,student_id,lesson_date)
                DO UPDATE SET status=excluded.status,comment=excluded.comment,marked_by=excluded.marked_by''',
                (course_id,student_id,lesson_date,status,comment,g.user['id']))
            db.commit(); log_action(g.user['id'],'mark','attendance',course_id)
            flash('Посещаемость сохранена.','success')
        return redirect(url_for('main.attendance',course_id=course_id))
    if g.user['role']=='student':
        records=db.execute('''SELECT a.*,u.full_name student_name FROM attendance a JOIN users u ON u.id=a.student_id
            WHERE a.course_id=? AND a.student_id=? ORDER BY a.lesson_date DESC''',
            (course_id,g.user['id'])).fetchall(); students=[]
    else:
        records=db.execute('''SELECT a.*,u.full_name student_name FROM attendance a JOIN users u ON u.id=a.student_id
            WHERE a.course_id=? ORDER BY a.lesson_date DESC,u.full_name''',(course_id,)).fetchall()
        students=db.execute('''SELECT u.id,u.full_name FROM enrollments e JOIN users u ON u.id=e.student_id
            WHERE e.course_id=? ORDER BY u.full_name''',(course_id,)).fetchall()
    return render_template('attendance.html',course=course,records=records,students=students)


@main_bp.route('/reports')
@roles_required('admin','teacher')
def reports():
    where='' if g.user['role']=='admin' else 'WHERE c.teacher_id=?'
    params=() if g.user['role']=='admin' else (g.user['id'],)
    rows=get_db().execute('''SELECT c.id,c.code,c.title,COUNT(DISTINCT e.student_id) students,
        COUNT(DISTINCT a.id) assignments,COUNT(DISTINCT s.id) submissions,ROUND(AVG(s.score),1) average_score
        FROM courses c LEFT JOIN enrollments e ON e.course_id=c.id
        LEFT JOIN assignments a ON a.course_id=c.id LEFT JOIN submissions s ON s.assignment_id=a.id '''
        +where+' GROUP BY c.id ORDER BY c.title',params).fetchall()
    return render_template('reports.html',rows=rows)


@main_bp.route('/reports/export.csv')
@roles_required('admin','teacher')
def export_report():
    where='' if g.user['role']=='admin' else 'WHERE c.teacher_id=?'
    params=() if g.user['role']=='admin' else (g.user['id'],)
    rows=get_db().execute('''SELECT c.code,c.title,COUNT(DISTINCT e.student_id) students,
        COUNT(DISTINCT a.id) assignments,COUNT(DISTINCT s.id) submissions,ROUND(AVG(s.score),1) average_score
        FROM courses c LEFT JOIN enrollments e ON e.course_id=c.id
        LEFT JOIN assignments a ON a.course_id=c.id LEFT JOIN submissions s ON s.assignment_id=a.id '''
        +where+' GROUP BY c.id ORDER BY c.title',params).fetchall()
    output=io.StringIO(); writer=csv.writer(output,delimiter=';')
    writer.writerow(['Код курса','Курс','Студенты','Задания','Сдано работ','Средний балл'])
    for r in rows: writer.writerow([r['code'],r['title'],r['students'],r['assignments'],r['submissions'],r['average_score'] or ''])
    response=make_response('\ufeff'+output.getvalue())
    response.headers['Content-Type']='text/csv; charset=utf-8'
    response.headers['Content-Disposition']='attachment; filename=campusflow_report.csv'
    log_action(g.user['id'],'export','report')
    return response


@main_bp.route('/users',methods=('GET','POST'))
@roles_required('admin')
def users():
    db=get_db()
    if request.method=='POST':
        name=request.form.get('full_name','').strip(); email=request.form.get('email','').strip().lower()
        password=request.form.get('password',''); role=request.form.get('role',''); group=request.form.get('study_group','').strip()
        if not name or not email or len(password)<8 or role not in ('admin','teacher','student'):
            flash('Проверьте данные. Пароль должен содержать не менее 8 символов.','danger')
        else:
            try:
                cur=db.execute('''INSERT INTO users(full_name,email,password_hash,role,study_group,created_at)
                    VALUES(?,?,?,?,?,?)''',(name,email,generate_password_hash(password),role,group,now_iso()))
                db.commit(); log_action(g.user['id'],'create','user',cur.lastrowid)
                flash('Учётная запись создана.','success')
            except Exception:
                db.rollback(); flash('Не удалось создать запись. Возможно, почта уже используется.','danger')
        return redirect(url_for('main.users'))
    rows=db.execute('SELECT id,full_name,email,role,study_group,created_at FROM users ORDER BY role,full_name').fetchall()
    return render_template('users.html',users=rows)


@main_bp.route('/profile',methods=('GET','POST'))
@login_required
def profile():
    db=get_db()
    if request.method=='POST':
        name=request.form.get('full_name','').strip()
        if not name: flash('Имя не может быть пустым.','danger')
        else:
            db.execute('UPDATE users SET full_name=? WHERE id=?',(name,g.user['id']))
            db.commit(); log_action(g.user['id'],'update','profile',g.user['id'])
            flash('Профиль обновлён.','success')
            return redirect(url_for('main.profile'))
    return render_template('profile.html',profile=db.execute('SELECT * FROM users WHERE id=?',(g.user['id'],)).fetchone())


@main_bp.route('/api/v1/overview')
@login_required
def api_overview():
    db=get_db(); role=g.user['role']
    if role=='student':
        courses=db.execute('SELECT COUNT(*) FROM enrollments WHERE student_id=?',(g.user['id'],)).fetchone()[0]
        submissions=db.execute('SELECT COUNT(*) FROM submissions WHERE student_id=?',(g.user['id'],)).fetchone()[0]
    else:
        cond='' if role=='admin' else ' WHERE teacher_id=?'; args=() if role=='admin' else (g.user['id'],)
        courses=db.execute('SELECT COUNT(*) FROM courses'+cond,args).fetchone()[0]
        submissions=db.execute('''SELECT COUNT(*) FROM submissions s JOIN assignments a ON a.id=s.assignment_id
            JOIN courses c ON c.id=a.course_id'''+('' if role=='admin' else ' WHERE c.teacher_id=?'),
            () if role=='admin' else (g.user['id'],)).fetchone()[0]
    return jsonify(user=g.user['full_name'],role=role,courses=courses,submissions=submissions)


@main_bp.app_errorhandler(403)
def forbidden(_error):
    return render_template('error.html',code=403,message='Недостаточно прав для просмотра этой страницы.'),403

@main_bp.app_errorhandler(404)
def not_found(_error):
    return render_template('error.html',code=404,message='Запрашиваемая страница не найдена.'),404
