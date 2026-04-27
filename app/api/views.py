from flask import jsonify, request, current_app
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta
from functools import wraps
import jwt
from app import db
from app.api import api
from app.auth.views import role_required
from app.models import (
    User, Department, AttendanceRecord, LeaveType, LeaveRequest,
    OvertimeType, OvertimeRequest, AttendanceBudget, BudgetTransaction,
    ExceptionAttendance, EquipmentType, Equipment, EquipmentReservation,
    Notification, InternalMessage, AttendanceStatistics
)

def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        token = None
        
        if 'Authorization' in request.headers:
            auth_header = request.headers['Authorization']
            if auth_header.startswith('Bearer '):
                token = auth_header.split(' ')[1]
        
        if not token:
            return jsonify({'error': 'Token缺失'}), 401
        
        try:
            data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
            current_api_user = User.query.get(data['user_id'])
            if not current_api_user:
                return jsonify({'error': '用户不存在'}), 401
        except jwt.ExpiredSignatureError:
            return jsonify({'error': 'Token已过期'}), 401
        except jwt.InvalidTokenError:
            return jsonify({'error': 'Token无效'}), 401
        
        return f(*args, **kwargs)
    
    return decorated

@api.route('/health')
def health_check():
    return jsonify({
        'status': 'ok',
        'timestamp': datetime.utcnow().isoformat(),
        'version': '1.0.0'
    })

@api.route('/auth/login', methods=['POST'])
def api_login():
    data = request.get_json()
    
    if not data or not 'username' in data or not 'password' in data:
        return jsonify({'error': '请提供用户名和密码'}), 400
    
    user = User.query.filter_by(username=data['username']).first()
    
    if not user or not user.verify_password(data['password']):
        return jsonify({'error': '用户名或密码错误'}), 401
    
    if not user.is_active:
        return jsonify({'error': '账户已被禁用'}), 403
    
    token = jwt.encode({
        'user_id': user.id,
        'exp': datetime.utcnow() + timedelta(hours=12)
    }, current_app.config['JWT_SECRET_KEY'], algorithm='HS256')
    
    return jsonify({
        'success': True,
        'token': token,
        'user': {
            'id': user.id,
            'username': user.username,
            'name': user.name,
            'employee_id': user.employee_id,
            'email': user.email,
            'position': user.position,
            'job_level': user.job_level,
            'department_id': user.department_id,
            'department_name': user.department.name if user.department else None,
            'is_admin': user.is_admin,
            'is_hr': user.is_hr,
            'is_manager': user.is_manager
        }
    })

@api.route('/user/profile')
@token_required
def get_profile():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    return jsonify({
        'id': user.id,
        'employee_id': user.employee_id,
        'username': user.username,
        'name': user.name,
        'email': user.email,
        'phone': user.phone,
        'gender': user.gender,
        'position': user.position,
        'job_level': user.job_level,
        'department_id': user.department_id,
        'department_name': user.department.name if user.department else None,
        'is_admin': user.is_admin,
        'is_hr': user.is_hr,
        'is_manager': user.is_manager,
        'join_date': user.join_date.isoformat() if user.join_date else None
    })

@api.route('/attendance/today')
@token_required
def get_today_attendance():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    today = date.today()
    record = AttendanceRecord.query.filter_by(
        user_id=user.id,
        date=today
    ).first()
    
    if record:
        return jsonify({
            'date': today.isoformat(),
            'check_in_time': record.check_in_time.isoformat() if record.check_in_time else None,
            'check_out_time': record.check_out_time.isoformat() if record.check_out_time else None,
            'status': record.status,
            'is_late': record.is_late,
            'is_early_leave': record.is_early_leave,
            'is_absent': record.is_absent,
            'work_duration': record.work_duration
        })
    
    return jsonify({
        'date': today.isoformat(),
        'check_in_time': None,
        'check_out_time': None,
        'status': None,
        'message': '今日尚未打卡'
    })

@api.route('/attendance/check-in', methods=['POST'])
@token_required
def api_check_in():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    today = date.today()
    now = datetime.now()
    
    def is_workday(day):
        return day.weekday() < 5
    
    if not is_workday(today):
        return jsonify({'error': '今天不是工作日'}), 400
    
    record = AttendanceRecord.query.filter_by(
        user_id=user.id,
        date=today
    ).first()
    
    if not record:
        record = AttendanceRecord(
            user_id=user.id,
            date=today
        )
        db.session.add(record)
    
    if record.check_in_time:
        return jsonify({'error': '今天已经打过卡了'}), 400
    
    record.check_in_time = now
    record.check_in_location = request.json.get('location', '办公室')
    record.check_in_method = request.json.get('method', 'api')
    
    from datetime import time
    WORK_START_TIME = time(9, 0)
    TOLERANCE_MINUTES = 10
    
    check_in_time_only = record.check_in_time.time()
    work_start_datetime = datetime.combine(date.today(), WORK_START_TIME)
    from datetime import timedelta
    allowed_late_time = (work_start_datetime + timedelta(minutes=TOLERANCE_MINUTES)).time()
    
    record.is_late = check_in_time_only > allowed_late_time
    
    if not record.check_out_time:
        record.is_absent = False
    
    record.status = 'normal' if not record.is_late else 'late'
    record.has_exception = False
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': '打卡成功',
        'check_in_time': record.check_in_time.isoformat(),
        'is_late': record.is_late,
        'status': record.status
    })

@api.route('/attendance/check-out', methods=['POST'])
@token_required
def api_check_out():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    today = date.today()
    now = datetime.now()
    
    def is_workday(day):
        return day.weekday() < 5
    
    if not is_workday(today):
        return jsonify({'error': '今天不是工作日'}), 400
    
    record = AttendanceRecord.query.filter_by(
        user_id=user.id,
        date=today
    ).first()
    
    if not record or not record.check_in_time:
        return jsonify({'error': '今天没有上班打卡记录'}), 400
    
    if record.check_out_time:
        return jsonify({'error': '今天已经打过下班卡了'}), 400
    
    record.check_out_time = now
    record.check_out_location = request.json.get('location', '办公室')
    record.check_out_method = request.json.get('method', 'api')
    
    from datetime import time
    WORK_END_TIME = time(18, 0)
    
    check_out_time_only = record.check_out_time.time()
    record.is_early_leave = check_out_time_only < WORK_END_TIME
    
    duration = record.check_out_time - record.check_in_time
    record.work_duration = duration.total_seconds() / 3600
    
    lunch_start = datetime.combine(record.check_in_time.date(), time(12, 0))
    lunch_end = datetime.combine(record.check_in_time.date(), time(13, 0))
    
    if record.check_in_time < lunch_end and record.check_out_time > lunch_start:
        overlap_start = max(record.check_in_time, lunch_start)
        overlap_end = min(record.check_out_time, lunch_end)
        lunch_duration = (overlap_end - overlap_start).total_seconds() / 3600
        record.work_duration = max(0, record.work_duration - lunch_duration)
    
    if record.is_late and record.is_early_leave:
        record.status = 'late_and_early'
    elif record.is_late:
        record.status = 'late'
    elif record.is_early_leave:
        record.status = 'early_leave'
    else:
        record.status = 'normal'
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': '下班打卡成功',
        'check_out_time': record.check_out_time.isoformat(),
        'is_early_leave': record.is_early_leave,
        'work_duration': record.work_duration,
        'status': record.status
    })

@api.route('/attendance/records')
@token_required
def get_attendance_records():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    status = request.args.get('status')
    
    query = AttendanceRecord.query.filter_by(user_id=user.id)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(AttendanceRecord.date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(AttendanceRecord.date <= end)
        except ValueError:
            pass
    
    if status:
        query = query.filter_by(status=status)
    
    pagination = query.order_by(AttendanceRecord.date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    records = pagination.items
    
    return jsonify({
        'records': [{
            'id': r.id,
            'date': r.date.isoformat(),
            'check_in_time': r.check_in_time.isoformat() if r.check_in_time else None,
            'check_out_time': r.check_out_time.isoformat() if r.check_out_time else None,
            'status': r.status,
            'is_late': r.is_late,
            'is_early_leave': r.is_early_leave,
            'is_absent': r.is_absent,
            'work_duration': r.work_duration,
            'has_exception': r.has_exception
        } for r in records],
        'total': pagination.total,
        'pages': pagination.pages,
        'current_page': page
    })

@api.route('/notifications/unread-count')
@token_required
def get_unread_count():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    count = Notification.query.filter_by(
        user_id=user.id,
        is_read=False
    ).count()
    
    return jsonify({
        'success': True,
        'unread_count': count
    })

@api.route('/notifications')
@token_required
def get_notifications():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    unread_only = request.args.get('unread_only', 'false').lower() == 'true'
    
    query = Notification.query.filter_by(user_id=user.id)
    
    if unread_only:
        query = query.filter_by(is_read=False)
    
    pagination = query.order_by(Notification.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    notifications = pagination.items
    
    return jsonify({
        'notifications': [{
            'id': n.id,
            'type': n.notification_type,
            'title': n.title,
            'message': n.message,
            'is_read': n.is_read,
            'created_at': n.created_at.isoformat()
        } for n in notifications],
        'total': pagination.total,
        'pages': pagination.pages,
        'current_page': page
    })

@api.route('/notifications/<int:notification_id>/mark-read', methods=['POST'])
@token_required
def mark_notification_read(notification_id):
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    notif = Notification.query.get_or_404(notification_id)
    
    if notif.user_id != user.id:
        return jsonify({'error': '无权操作此通知'}), 403
    
    if not notif.is_read:
        notif.mark_as_read()
        db.session.commit()
    
    return jsonify({
        'success': True,
        'message': '已标记为已读'
    })

@api.route('/dashboard/stats')
@token_required
def get_dashboard_stats():
    token = request.headers['Authorization'].split(' ')[1]
    data = jwt.decode(token, current_app.config['JWT_SECRET_KEY'], algorithms=['HS256'])
    user = User.query.get(data['user_id'])
    
    today = date.today()
    current_year = today.year
    current_month = today.month
    
    first_day = date(current_year, current_month, 1)
    if current_month == 12:
        last_day = date(current_year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(current_year, current_month + 1, 1) - timedelta(days=1)
    
    attendance_query = db.session.query(
        func.count(AttendanceRecord.id).label('total'),
        func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
        func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
        func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count')
    ).filter(
        AttendanceRecord.user_id == user.id,
        AttendanceRecord.date >= first_day,
        AttendanceRecord.date <= last_day
    ).first()
    
    leave_count = LeaveRequest.query.filter(
        LeaveRequest.user_id == user.id,
        LeaveRequest.status == 'approved',
        LeaveRequest.start_date >= first_day
    ).count()
    
    overtime_count = OvertimeRequest.query.filter(
        OvertimeRequest.user_id == user.id,
        OvertimeRequest.status == 'approved',
        OvertimeRequest.date >= first_day
    ).count()
    
    pending_leaves = LeaveRequest.query.filter_by(
        user_id=user.id,
        status='pending'
    ).count()
    
    pending_overtimes = OvertimeRequest.query.filter_by(
        user_id=user.id,
        status='pending'
    ).count()
    
    pending_exceptions = ExceptionAttendance.query.filter_by(
        user_id=user.id,
        status='pending'
    ).count()
    
    unread_notifications = Notification.query.filter_by(
        user_id=user.id,
        is_read=False
    ).count()
    
    today_record = AttendanceRecord.query.filter_by(
        user_id=user.id,
        date=today
    ).first()
    
    return jsonify({
        'today': {
            'date': today.isoformat(),
            'check_in_time': today_record.check_in_time.isoformat() if today_record and today_record.check_in_time else None,
            'check_out_time': today_record.check_out_time.isoformat() if today_record and today_record.check_out_time else None,
            'status': today_record.status if today_record else None
        },
        'month_summary': {
            'total_days': attendance_query.total or 0,
            'late_count': attendance_query.late_count or 0,
            'early_leave_count': attendance_query.early_leave_count or 0,
            'absent_count': attendance_query.absent_count or 0,
            'leave_count': leave_count,
            'overtime_count': overtime_count
        },
        'pending': {
            'leaves': pending_leaves,
            'overtimes': pending_overtimes,
            'exceptions': pending_exceptions
        },
        'unread_notifications': unread_notifications
    })
