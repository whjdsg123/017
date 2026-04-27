from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from flask_mail import Mail
from flask_migrate import Migrate
from config import config

db = SQLAlchemy()
login_manager = LoginManager()
mail = Mail()
migrate = Migrate()

login_manager.login_view = 'auth.login'
login_manager.login_message = '请先登录访问此页面'
login_manager.session_protection = 'strong'

def create_app(config_name='default'):
    app = Flask(__name__)
    app.config.from_object(config[config_name])
    
    from app.scheduler import SchedulerConfig
    app.config.from_object(SchedulerConfig)
    
    db.init_app(app)
    login_manager.init_app(app)
    mail.init_app(app)
    migrate.init_app(app, db)
    
    from app.auth import auth as auth_blueprint
    app.register_blueprint(auth_blueprint, url_prefix='/auth')
    
    from app.main import main as main_blueprint
    app.register_blueprint(main_blueprint)
    
    from app.api import api as api_blueprint
    app.register_blueprint(api_blueprint, url_prefix='/api')
    
    from app.attendance import attendance as attendance_blueprint
    app.register_blueprint(attendance_blueprint, url_prefix='/attendance')
    
    from app.leave import leave as leave_blueprint
    app.register_blueprint(leave_blueprint, url_prefix='/leave')
    
    from app.overtime import overtime as overtime_blueprint
    app.register_blueprint(overtime_blueprint, url_prefix='/overtime')
    
    from app.budget import budget as budget_blueprint
    app.register_blueprint(budget_blueprint, url_prefix='/budget')
    
    from app.exception_attendance import exception_attendance as exception_attendance_blueprint
    app.register_blueprint(exception_attendance_blueprint, url_prefix='/exception')
    
    from app.equipment import equipment as equipment_blueprint
    app.register_blueprint(equipment_blueprint, url_prefix='/equipment')
    
    from app.notification import notification as notification_blueprint
    app.register_blueprint(notification_blueprint, url_prefix='/notification')
    
    with app.app_context():
        from app.scheduler import init_scheduler
        init_scheduler(app)
    
    return app
