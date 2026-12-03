from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from .db import get_db, log_action
from .security import verify_password

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=('GET','POST'))
def login():
    if g.user:
        return redirect(url_for('main.dashboard'))
    if request.method == 'POST':
        email = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        user = get_db().execute('SELECT * FROM users WHERE email=? COLLATE NOCASE', (email,)).fetchone()
        if user is not None and verify_password(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            log_action(user['id'], 'login', 'user', user['id'])
            return redirect(url_for('main.dashboard'))
        flash('Неверная электронная почта или пароль.', 'danger')
    return render_template('login.html')

@auth_bp.route('/logout', methods=('POST',))
def logout():
    user_id = session.get('user_id')
    if user_id:
        log_action(user_id, 'logout', 'user', user_id)
    session.clear()
    flash('Вы вышли из системы.', 'info')
    return redirect(url_for('auth.login'))
