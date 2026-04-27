from datetime import datetime, date
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from app import db, login_manager

class Department(db.Model):
    __tablename__ = 'departments'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    description = db.Column(db.Text)
    manager_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    users = db.relationship('User', backref='department', foreign_keys='User.department_id', lazy='dynamic')
    manager = db.relationship('User', foreign_keys=[manager_id], backref='managed_department', uselist=False)
    budgets = db.relationship('AttendanceBudget', backref='department', lazy='dynamic')
    
    def __repr__(self):
        return f'<Department {self.name}>'

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.String(32), unique=True, nullable=False)
    username = db.Column(db.String(64), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    phone = db.Column(db.String(20))
    password_hash = db.Column(db.String(128))
    name = db.Column(db.String(64), nullable=False)
    gender = db.Column(db.String(10))
    position = db.Column(db.String(64))
    job_level = db.Column(db.Integer, default=1)
    department_id = db.Column(db.Integer, db.ForeignKey('departments.id'))
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)
    is_hr = db.Column(db.Boolean, default=False)
    is_manager = db.Column(db.Boolean, default=False)
    join_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    attendance_records = db.relationship('AttendanceRecord', backref='user', lazy='dynamic')
    leave_requests = db.relationship('LeaveRequest', backref='user', lazy='dynamic')
    overtime_requests = db.relationship('OvertimeRequest', backref='user', lazy='dynamic')
    exception_requests = db.relationship('ExceptionAttendance', backref='user', lazy='dynamic')
    equipment_reservations = db.relationship('EquipmentReservation', backref='user', lazy='dynamic')
    notifications = db.relationship('Notification', backref='user', lazy='dynamic')
    sent_messages = db.relationship('InternalMessage', backref='sender', lazy='dynamic')
    
    @property
    def password(self):
        raise AttributeError('password is not a readable attribute')
    
    @password.setter
    def password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def verify_password(self, password):
        return check_password_hash(self.password_hash, password)
    
    def get_full_name(self):
        return self.name or self.username
    
    def __repr__(self):
        return f'<User {self.username}>'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

class AttendanceRecord(db.Model):
    __tablename__ = 'attendance_records'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    date = db.Column(db.Date, nullable=False)
    
    check_in_time = db.Column(db.DateTime)
    check_out_time = db.Column(db.DateTime)
    
    check_in_location = db.Column(db.String(128))
    check_out_location = db.Column(db.String(128))
    
    check_in_method = db.Column(db.String(32))
    check_out_method = db.Column(db.String(32))
    
    status = db.Column(db.String(32), default='normal')
    is_late = db.Column(db.Boolean, default=False)
    is_early_leave = db.Column(db.Boolean, default=False)
    is_absent = db.Column(db.Boolean, default=False)
    work_duration = db.Column(db.Float, default=0)
    
    has_exception = db.Column(db.Boolean, default=False)
    exception_resolved = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (db.UniqueConstraint('user_id', 'date', name='_user_date_uc'),)
    
    def __repr__(self):
        return f'<AttendanceRecord {self.user_id} {self.date}>'

class LeaveType(db.Model):
    __tablename__ = 'leave_types'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    code = db.Column(db.String(32), unique=True, nullable=False)
    description = db.Column(db.Text)
    default_days = db.Column(db.Integer, default=0)
    is_paid = db.Column(db.Boolean, default=True)
    requires_approval = db.Column(db.Boolean, default=True)
    is_active = db.Column(db.Boolean, default=True)
    
    leave_requests = db.relationship('LeaveRequest', backref='leave_type', lazy='dynamic')
    
    def __repr__(self):
        return f'<LeaveType {self.name}>'

class LeaveRequest(db.Model):
    __tablename__ = 'leave_requests'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    leave_type_id = db.Column(db.Integer, db.ForeignKey('leave_types.id'), nullable=False)
    
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time)
    end_time = db.Column(db.Time)
    
    total_days = db.Column(db.Float, default=0)
    total_hours = db.Column(db.Float, default=0)
    
    reason = db.Column(db.Text, nullable=False)
    attachment_url = db.Column(db.String(256))
    
    status = db.Column(db.String(32), default='pending')
    reviewer_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    reviewer_comment = db.Column(db.Text)
    reviewed_at = db.Column(db.DateTime)
    
    is_expired = db.Column(db.Boolean, default=False)
    expiration_reminder_sent = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    reviewer = db.relationship('User', foreign_keys=[reviewer_id], backref='reviewed_leaves', uselist=False)
    
    def __repr__(self):
        return f'<LeaveRequest {self.id} {self.status}>'

class OvertimeType(db.Model):
    __tablename__ = 'overtime_types'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    code = db.Column(db.String(32), unique=True, nullable=False)
    description = db.Column(db.Text)
    pay_rate = db.Column(db.Float, default=1.5)
    is_active = db.Column(db.Boolean, default=True)
    
    overtime_requests = db.relationship('OvertimeRequest', backref='overtime_type', lazy='dynamic')
    
    def __repr__(self):
        return f'<OvertimeType {self.name}>'

class OvertimeRequest(db.Model):
    __tablename__ = 'overtime_requests'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    overtime_type_id = db.Column(db.Integer, db.ForeignKey('overtime_types.id'), nullable=False)
    
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    
    total_hours = db.Column(db.Float, default=0)
    
    reason = db.Column(db.Text, nullable=False)
    project_name = db.Column(db.String(128))
    
    status = db.Column(db.String(32), default='pending')
    reviewer_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    reviewer_comment = db.Column(db.Text)
    reviewed_at = db.Column(db.DateTime)
    
    reminder_sent = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    reviewer = db.relationship('User', foreign_keys=[reviewer_id], backref='reviewed_overtimes', uselist=False)
    
    def __repr__(self):
        return f'<OvertimeRequest {self.id} {self.status}>'

class AttendanceBudget(db.Model):
    __tablename__ = 'attendance_budgets'
    
    id = db.Column(db.Integer, primary_key=True)
    department_id = db.Column(db.Integer, db.ForeignKey('departments.id'), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    
    total_budget = db.Column(db.Float, default=0)
    frozen_amount = db.Column(db.Float, default=0)
    used_amount = db.Column(db.Float, default=0)
    remaining_budget = db.Column(db.Float, default=0)
    
    full_attendance_bonus_per_person = db.Column(db.Float, default=200)
    late_penalty_amount = db.Column(db.Float, default=50)
    absent_penalty_amount = db.Column(db.Float, default=200)
    
    status = db.Column(db.String(32), default='active')
    last_calculated_at = db.Column(db.DateTime)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (db.UniqueConstraint('department_id', 'year', 'month', name='_dept_year_month_uc'),)
    
    transactions = db.relationship('BudgetTransaction', backref='budget', lazy='dynamic')
    
    def calculate_remaining(self):
        self.remaining_budget = self.total_budget - self.frozen_amount - self.used_amount
        return self.remaining_budget
    
    def __repr__(self):
        return f'<AttendanceBudget {self.department_id} {self.year}-{self.month}>'

class BudgetTransaction(db.Model):
    __tablename__ = 'budget_transactions'
    
    id = db.Column(db.Integer, primary_key=True)
    budget_id = db.Column(db.Integer, db.ForeignKey('attendance_budgets.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    
    transaction_type = db.Column(db.String(32), nullable=False)
    amount = db.Column(db.Float, default=0)
    
    description = db.Column(db.Text)
    reference_id = db.Column(db.Integer)
    reference_type = db.Column(db.String(64))
    
    is_freeze = db.Column(db.Boolean, default=False)
    is_release = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    user = db.relationship('User', backref='budget_transactions', uselist=False)
    
    def __repr__(self):
        return f'<BudgetTransaction {self.id} {self.transaction_type} {self.amount}>'

class ExceptionAttendance(db.Model):
    __tablename__ = 'exception_attendances'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    attendance_record_id = db.Column(db.Integer, db.ForeignKey('attendance_records.id'))
    
    exception_type = db.Column(db.String(32), nullable=False)
    date = db.Column(db.Date, nullable=False)
    description = db.Column(db.Text, nullable=False)
    
    proof_url = db.Column(db.String(256))
    
    is_duplicate = db.Column(db.Boolean, default=False)
    duplicate_of_id = db.Column(db.Integer, db.ForeignKey('exception_attendances.id'))
    
    status = db.Column(db.String(32), default='pending')
    hr_reviewer_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    hr_comment = db.Column(db.Text)
    reviewed_at = db.Column(db.DateTime)
    
    correction_applied = db.Column(db.Boolean, default=False)
    correction_details = db.Column(db.Text)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    attendance_record = db.relationship('AttendanceRecord', backref='exceptions', uselist=False)
    hr_reviewer = db.relationship('User', foreign_keys=[hr_reviewer_id], backref='reviewed_exceptions', uselist=False)
    duplicates = db.relationship('ExceptionAttendance', backref=db.backref('original', remote_side=[id]), lazy='dynamic')
    
    def __repr__(self):
        return f'<ExceptionAttendance {self.id} {self.status}>'

class EquipmentType(db.Model):
    __tablename__ = 'equipment_types'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), unique=True, nullable=False)
    code = db.Column(db.String(32), unique=True, nullable=False)
    description = db.Column(db.Text)
    min_job_level = db.Column(db.Integer, default=1)
    
    is_active = db.Column(db.Boolean, default=True)
    
    equipments = db.relationship('Equipment', backref='equipment_type', lazy='dynamic')
    
    def __repr__(self):
        return f'<EquipmentType {self.name}>'

class Equipment(db.Model):
    __tablename__ = 'equipments'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), nullable=False)
    equipment_type_id = db.Column(db.Integer, db.ForeignKey('equipment_types.id'), nullable=False)
    
    code = db.Column(db.String(32), unique=True)
    location = db.Column(db.String(128))
    description = db.Column(db.Text)
    
    qr_code_url = db.Column(db.String(256))
    status = db.Column(db.String(32), default='available')
    
    is_active = db.Column(db.Boolean, default=True)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    reservations = db.relationship('EquipmentReservation', backref='equipment', lazy='dynamic')
    
    def __repr__(self):
        return f'<Equipment {self.name}>'

class EquipmentReservation(db.Model):
    __tablename__ = 'equipment_reservations'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    equipment_id = db.Column(db.Integer, db.ForeignKey('equipments.id'), nullable=False)
    
    reservation_date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    
    purpose = db.Column(db.Text)
    
    authorization_code = db.Column(db.String(64))
    is_authorized = db.Column(db.Boolean, default=False)
    authorized_at = db.Column(db.DateTime)
    authorized_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    
    actual_start_time = db.Column(db.DateTime)
    actual_end_time = db.Column(db.DateTime)
    
    status = db.Column(db.String(32), default='reserved')
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    authorized_by = db.relationship('User', foreign_keys=[authorized_by_id], backref='authorizations', uselist=False)
    
    def __repr__(self):
        return f'<EquipmentReservation {self.id} {self.status}>'

class Notification(db.Model):
    __tablename__ = 'notifications'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    notification_type = db.Column(db.String(32), nullable=False)
    title = db.Column(db.String(128), nullable=False)
    message = db.Column(db.Text, nullable=False)
    
    reference_id = db.Column(db.Integer)
    reference_type = db.Column(db.String(64))
    
    is_read = db.Column(db.Boolean, default=False)
    read_at = db.Column(db.DateTime)
    
    email_sent = db.Column(db.Boolean, default=False)
    email_sent_at = db.Column(db.DateTime)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def mark_as_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = datetime.utcnow()
    
    def __repr__(self):
        return f'<Notification {self.id} {self.notification_type}>'

class InternalMessage(db.Model):
    __tablename__ = 'internal_messages'
    
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    recipient_id = db.Column(db.Integer, nullable=False)
    recipient_type = db.Column(db.String(32), default='user')
    
    subject = db.Column(db.String(128), nullable=False)
    content = db.Column(db.Text, nullable=False)
    
    is_read = db.Column(db.Boolean, default=False)
    read_at = db.Column(db.DateTime)
    
    is_important = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def __repr__(self):
        return f'<InternalMessage {self.id} {self.subject}>'

class AttendanceStatistics(db.Model):
    __tablename__ = 'attendance_statistics'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    year = db.Column(db.Integer, nullable=False)
    month = db.Column(db.Integer, nullable=False)
    
    total_work_days = db.Column(db.Integer, default=0)
    actual_work_days = db.Column(db.Integer, default=0)
    
    late_count = db.Column(db.Integer, default=0)
    early_leave_count = db.Column(db.Integer, default=0)
    absent_count = db.Column(db.Integer, default=0)
    
    leave_days = db.Column(db.Float, default=0)
    overtime_hours = db.Column(db.Float, default=0)
    
    full_attendance = db.Column(db.Boolean, default=False)
    
    attendance_rate = db.Column(db.Float, default=100)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    __table_args__ = (db.UniqueConstraint('user_id', 'year', 'month', name='_user_year_month_stat_uc'),)
    
    user = db.relationship('User', backref='attendance_statistics', uselist=False)
    
    def __repr__(self):
        return f'<AttendanceStatistics {self.user_id} {self.year}-{self.month}>'
