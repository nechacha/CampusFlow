import os
from pathlib import Path
from datetime import date
from flask import Flask, g, session
from .db import close_db, get_db, init_db
from .auth import auth_bp
from .views import main_bp
from .demo import register_cli

def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get('CAMPUSFLOW_SECRET', 'dev-key-change-before-deployment'),
        DATABASE=str(Path(app.instance_path) / 'campusflow.sqlite'),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
    )
    if test_config:
        app.config.update(test_config)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_user():
        user_id = session.get('user_id')
        g.user = None
        if user_id:
            g.user = get_db().execute(
                'SELECT id,full_name,email,role,study_group,created_at FROM users WHERE id=?',
                (user_id,)).fetchone()

    @app.context_processor
    def template_globals():
        return {'today_label': date.today().strftime('%d.%m.%Y')}

    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    register_cli(app)
    with app.app_context():
        init_db()
    return app
