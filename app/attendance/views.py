from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta, time
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
from flask import current_app
from app import db
from app.attendance import attendance
from app.auth.views import role_required
from app.models import (
    User, Department, AttendanceRecord, LeaveRequest, 
    OvertimeRequest, AttendanceStatistics, Notification
)

WORK_START_TIME_STR = current_app.config.get('WORK_START_TIME', '09:00')
WORK_END_TIME_STR = current_app.config.get('WORK_END_TIME', '18:00')
TOLERANCE_MINUTES = current_app.config.get('ATTENDANCE_TOLERANCE_MINUTES', 10)

def parse_time(time_str):
    return datetime.strptime(time_str, '%H:%M').time()

WORK_START_TIME = parse_time(WORK_START_TIME_STR)
WORK_END_TIME = parse_time(WORK_END_TIME_STR)

def is_workday(day):
    return day.weekday() < 5

def calculate_status(record):
    if not record.check_in_time and not record.check_out_time:
        record.is_absent = True
        record.status = 'absent'
        record.work_duration = 0
        return
    
    record.is_absent = False
    record.is_late = False
    record.is_early_leave = False
    
    if record.check_in_time:
        check_in_time_only = record.check_in_time.time()
        
        tolerance_delta = timedelta(minutes=TOLERANCE_MINUTES)
        work_start_datetime = datetime.combine(date.today(), WORK_START_TIME)
        allowed_late_time = (work_start_datetime + tolerance_delta).time()
        
        if check_in_time_only > allowed_late_time:
            record.is_late = True
    
    if record.check_out_time:
        check_out_time_only = record.check_out_time.time()
        
        if check_out_time_only < WORK_END_TIME:
            record.is_early_leave = True
    
    if record.check_in_time and record.check_out_time:
        duration = record.check_out_time - record.check_in_time
        record.work_duration = duration.total_seconds() / 3600
        
        lunch_start = datetime.combine(record.check_in_time.date(), time(12, 0))
        lunch_end = datetime.combine(record.check_in_time.date(), time(13, 0))
        
        if record.check_in_time < lunch_end and record.check_out_time > lunch_start:
            overlap_start = max(record.check_in_time, lunch_start)
            overlap_end = min(record.check_out_time, lunch_end)
            lunch_duration = (overlap_end - overlap_start).total_seconds() / 3600
            record.work_duration = max(0, record.work_duration - lunch_duration)
    else:
        record.work_duration = 0
    
    if record.is_absent:
        record.status = 'absent'
    elif record.is_late and record.is_early_leave:
        record.status = 'late_and_early'
    elif record.is_late:
        record.status = 'late'
    elif record.is_early_leave:
        record.status = 'early_leave'
    elif not record.check_in_time or not record.check_out_time:
        record.status = 'incomplete'
    else:
        record.status = 'normal'
    
    return record

@attendance.route('/check-in', methods=['POST'])
@login_required
def check_in():
    today = date.today()
    now = datetime.now()
    
    if not is_workday(today):
        if request.is_json:
            return jsonify({'error': '今天不是工作日'}), 400
        flash('今天不是工作日', 'warning')
        return redirect(url_for('main.index'))
    
    record = AttendanceRecord.query.filter_by(
        user_id=current_user.id,
        date=today
    ).first()
    
    if not record:
        record = AttendanceRecord(
            user_id=current_user.id,
            date=today
        )
        db.session.add(record)
    
    if record.check_in_time:
        if request.is_json:
            return jsonify({'error': '今天已经打过卡了'}), 400
        flash('今天已经打过卡了', 'warning')
        return redirect(url_for('main.index'))
    
    record.check_in_time = now
    record.check_in_location = request.form.get('location') or request.json.get('location', '办公室')
    record.check_in_method = request.form.get('method') or request.json.get('method', 'system')
    
    calculate_status(record)
    db.session.commit()
    
    if record.is_late:
        notification = Notification(
            user_id=current_user.id,
            notification_type='late_alert',
            title='迟到提醒',
            message=f'您今天 {record.check_in_time.strftime("%H:%M")} 打卡上班，已迟到。'
        )
        db.session.add(notification)
        db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '打卡成功',
            'check_in_time': record.check_in_time.isoformat(),
            'is_late': record.is_late,
            'status': record.status
        })
    
    if record.is_late:
        flash(f'打卡成功，已迟到', 'warning')
    else:
        flash('打卡成功', 'success')
    
    return redirect(url_for('main.index'))

@attendance.route('/check-out', methods=['POST'])
@login_required
def check_out():
    today = date.today()
    now = datetime.now()
    
    if not is_workday(today):
        if request.is_json:
            return jsonify({'error': '今天不是工作日'}), 400
        flash('今天不是工作日', 'warning')
        return redirect(url_for('main.index'))
    
    record = AttendanceRecord.query.filter_by(
        user_id=current_user.id,
        date=today
    ).first()
    
    if not record:
        if request.is_json:
            return jsonify({'error': '今天没有上班打卡记录'}), 400
        flash('今天没有上班打卡记录', 'danger')
        return redirect(url_for('main.index'))
    
    if record.check_out_time:
        if request.is_json:
            return jsonify({'error': '今天已经打过下班卡了'}), 400
        flash('今天已经打过下班卡了', 'warning')
        return redirect(url_for('main.index'))
    
    record.check_out_time = now
    record.check_out_location = request.form.get('location') or request.json.get('location', '办公室')
    record.check_out_method = request.form.get('method') or request.json.get('method', 'system')
    
    calculate_status(record)
    db.session.commit()
    
    if record.is_early_leave:
        notification = Notification(
            user_id=current_user.id,
            notification_type='early_leave_alert',
            title='早退提醒',
            message=f'您今天 {record.check_out_time.strftime("%H:%M")} 打卡下班，已早退。'
        )
        db.session.add(notification)
        db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '下班打卡成功',
            'check_out_time': record.check_out_time.isoformat(),
            'is_early_leave': record.is_early_leave,
            'work_duration': record.work_duration,
            'status': record.status
        })
    
    if record.is_early_leave:
        flash(f'下班打卡成功，已早退', 'warning')
    else:
        flash('下班打卡成功', 'success')
    
    return redirect(url_for('main.index'))

@attendance.route('/records')
@login_required
def records():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    status = request.args.get('status')
    
    query = AttendanceRecord.query.filter_by(user_id=current_user.id)
    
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
    
    if request.is_json:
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
                'has_exception': r.has_exception,
                'exception_resolved': r.exception_resolved
            } for r in records],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('attendance/records.html', 
                          records=records,
                          pagination=pagination,
                          start_date=start_date,
                          end_date=end_date,
                          status=status)

@attendance.route('/records/<int:record_id>')
@login_required
def record_detail(record_id):
    record = AttendanceRecord.query.get_or_404(record_id)
    
    if record.user_id != current_user.id and not current_user.is_hr and not current_user.is_admin:
        if request.is_json:
            return jsonify({'error': '无权访问此记录'}), 403
        flash('无权访问此记录', 'danger')
        return redirect(url_for('attendance.records'))
    
    if request.is_json:
        return jsonify({
            'id': record.id,
            'user_id': record.user_id,
            'user_name': record.user.name,
            'date': record.date.isoformat(),
            'check_in_time': record.check_in_time.isoformat() if record.check_in_time else None,
            'check_out_time': record.check_out_time.isoformat() if record.check_out_time else None,
            'check_in_location': record.check_in_location,
            'check_out_location': record.check_out_location,
            'check_in_method': record.check_in_method,
            'check_out_method': record.check_out_method,
            'status': record.status,
            'is_late': record.is_late,
            'is_early_leave': record.is_early_leave,
            'is_absent': record.is_absent,
            'work_duration': record.work_duration,
            'has_exception': record.has_exception,
            'exception_resolved': record.exception_resolved
        })
    
    return render_template('attendance/record_detail.html', record=record)

@attendance.route('/statistics')
@login_required
def statistics():
    year = request.args.get('year', date.today().year, type=int)
    month = request.args.get('month', date.today().month, type=int)
    
    stats = AttendanceStatistics.query.filter_by(
        user_id=current_user.id,
        year=year,
        month=month
    ).first()
    
    first_day = date(year, month, 1)
    if month == 12:
        last_day = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(year, month + 1, 1) - timedelta(days=1)
    
    records_query = db.session.query(
        func.count(AttendanceRecord.id).label('total'),
        func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
        func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
        func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count'),
        func.sum(AttendanceRecord.work_duration).label('total_work_duration')
    ).filter(
        AttendanceRecord.user_id == current_user.id,
        AttendanceRecord.date >= first_day,
        AttendanceRecord.date <= last_day
    ).first()
    
    if request.is_json:
        return jsonify({
            'year': year,
            'month': month,
            'summary': {
                'total_days': records_query.total or 0,
                'late_count': records_query.late_count or 0,
                'early_leave_count': records_query.early_leave_count or 0,
                'absent_count': records_query.absent_count or 0,
                'total_work_hours': records_query.total_work_duration or 0
            },
            'statistics': {
                'full_attendance': stats.full_attendance if stats else None,
                'attendance_rate': stats.attendance_rate if stats else None,
                'leave_days': stats.leave_days if stats else None,
                'overtime_hours': stats.overtime_hours if stats else None
            }
        })
    
    return render_template('attendance/statistics.html',
                          stats=stats,
                          year=year,
                          month=month,
                          records_query=records_query)

@attendance.route('/admin/records')
@login_required
@role_required('admin', 'hr', 'manager')
def admin_records():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    user_id = request.args.get('user_id', type=int)
    department_id = request.args.get('department_id', type=int)
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    status = request.args.get('status')
    
    query = AttendanceRecord.query
    
    if user_id:
        query = query.filter_by(user_id=user_id)
    elif current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        if current_user.department_id:
            dept_users = User.query.filter_by(
                department_id=current_user.department_id,
                is_active=True
            ).all()
            user_ids = [u.id for u in dept_users]
            query = query.filter(AttendanceRecord.user_id.in_(user_ids))
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(AttendanceRecord.user_id.in_(user_ids))
    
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
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'records': [{
                'id': r.id,
                'user_id': r.user_id,
                'user_name': r.user.name,
                'employee_id': r.user.employee_id,
                'department': r.user.department.name if r.user.department else None,
                'date': r.date.isoformat(),
                'check_in_time': r.check_in_time.isoformat() if r.check_in_time else None,
                'check_out_time': r.check_out_time.isoformat() if r.check_out_time else None,
                'status': r.status,
                'is_late': r.is_late,
                'is_early_leave': r.is_early_leave,
                'is_absent': r.is_absent,
                'work_duration': r.work_duration
            } for r in records],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('attendance/admin_records.html',
                          records=records,
                          pagination=pagination,
                          departments=departments,
                          user_id=user_id,
                          department_id=department_id,
                          start_date=start_date,
                          end_date=end_date,
                          status=status)

@attendance.route('/admin/statistics')
@login_required
@role_required('admin', 'hr')
def admin_statistics():
    year = request.args.get('year', date.today().year, type=int)
    month = request.args.get('month', date.today().month, type=int)
    department_id = request.args.get('department_id', type=int)
    
    first_day = date(year, month, 1)
    if month == 12:
        last_day = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(year, month + 1, 1) - timedelta(days=1)
    
    query = db.session.query(
        AttendanceRecord.user_id,
        func.count(AttendanceRecord.id).label('total_days'),
        func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
        func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
        func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count'),
        func.sum(AttendanceRecord.work_duration).label('total_work_duration')
    ).filter(
        AttendanceRecord.date >= first_day,
        AttendanceRecord.date <= last_day
    )
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(AttendanceRecord.user_id.in_(user_ids))
    
    stats = query.group_by(AttendanceRecord.user_id).all()
    
    user_stats = []
    for stat in stats:
        user = User.query.get(stat.user_id)
        if user:
            user_stats.append({
                'user': user,
                'total_days': stat.total_days,
                'late_count': stat.late_count or 0,
                'early_leave_count': stat.early_leave_count or 0,
                'absent_count': stat.absent_count or 0,
                'total_work_duration': stat.total_work_duration or 0
            })
    
    departments = Department.query.all()
    
    overall_stats = {
        'total_users': len(user_stats),
        'total_late': sum(s['late_count'] for s in user_stats),
        'total_early_leave': sum(s['early_leave_count'] for s in user_stats),
        'total_absent': sum(s['absent_count'] for s in user_stats)
    }
    
    if request.is_json:
        return jsonify({
            'year': year,
            'month': month,
            'overall_stats': overall_stats,
            'user_stats': [{
                'user_id': s['user'].id,
                'user_name': s['user'].name,
                'employee_id': s['user'].employee_id,
                'department': s['user'].department.name if s['user'].department else None,
                'total_days': s['total_days'],
                'late_count': s['late_count'],
                'early_leave_count': s['early_leave_count'],
                'absent_count': s['absent_count'],
                'total_work_hours': s['total_work_duration']
            } for s in user_stats]
        })
    
    return render_template('attendance/admin_statistics.html',
                          user_stats=user_stats,
                          overall_stats=overall_stats,
                          departments=departments,
                          year=year,
                          month=month,
                          department_id=department_id)
