from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta
from sqlalchemy import func, and_
from app import db
from app.main import main
from app.models import (
    User, Department, AttendanceRecord, LeaveRequest, 
    OvertimeRequest, Notification, AttendanceStatistics,
    ExceptionAttendance, EquipmentReservation
)

@main.route('/')
@login_required
def index():
    today = date.today()
    
    today_attendance = AttendanceRecord.query.filter_by(
        user_id=current_user.id,
        date=today
    ).first()
    
    pending_leaves = LeaveRequest.query.filter_by(
        user_id=current_user.id,
        status='pending'
    ).count()
    
    pending_overtimes = OvertimeRequest.query.filter_by(
        user_id=current_user.id,
        status='pending'
    ).count()
    
    pending_exceptions = ExceptionAttendance.query.filter_by(
        user_id=current_user.id,
        status='pending'
    ).count()
    
    unread_notifications = Notification.query.filter_by(
        user_id=current_user.id,
        is_read=False
    ).count()
    
    stats_this_month = None
    current_year = today.year
    current_month = today.month
    stats_this_month = AttendanceStatistics.query.filter_by(
        user_id=current_user.id,
        year=current_year,
        month=current_month
    ).first()
    
    is_manager = current_user.is_manager or current_user.is_admin or current_user.is_hr
    
    if is_manager:
        if current_user.is_manager and current_user.department_id:
            dept_users = User.query.filter_by(
                department_id=current_user.department_id,
                is_active=True
            ).all()
            user_ids = [u.id for u in dept_users]
        else:
            user_ids = [u.id for u in User.query.filter_by(is_active=True).all()]
        
        pending_approval_leaves = LeaveRequest.query.filter(
            LeaveRequest.status == 'pending',
            LeaveRequest.user_id.in_(user_ids)
        ).count()
        
        pending_approval_overtimes = OvertimeRequest.query.filter(
            OvertimeRequest.status == 'pending',
            OvertimeRequest.user_id.in_(user_ids)
        ).count()
        
        pending_approval_exceptions = 0
        if current_user.is_hr:
            pending_approval_exceptions = ExceptionAttendance.query.filter_by(
                status='pending'
            ).count()
    else:
        pending_approval_leaves = 0
        pending_approval_overtimes = 0
        pending_approval_exceptions = 0
    
    return render_template('main/index.html',
                          today_attendance=today_attendance,
                          today=today,
                          pending_leaves=pending_leaves,
                          pending_overtimes=pending_overtimes,
                          pending_exceptions=pending_exceptions,
                          unread_notifications=unread_notifications,
                          stats_this_month=stats_this_month,
                          is_manager=is_manager,
                          pending_approval_leaves=pending_approval_leaves,
                          pending_approval_overtimes=pending_approval_overtimes,
                          pending_approval_exceptions=pending_approval_exceptions)

@main.route('/dashboard-stats')
@login_required
def dashboard_stats():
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
        AttendanceRecord.user_id == current_user.id,
        AttendanceRecord.date >= first_day,
        AttendanceRecord.date <= last_day
    ).first()
    
    leave_query = db.session.query(
        func.count(LeaveRequest.id).label('total'),
        func.sum(LeaveRequest.total_days).label('total_days')
    ).filter(
        LeaveRequest.user_id == current_user.id,
        LeaveRequest.status == 'approved',
        LeaveRequest.start_date >= first_day
    ).first()
    
    overtime_query = db.session.query(
        func.count(OvertimeRequest.id).label('total'),
        func.sum(OvertimeRequest.total_hours).label('total_hours')
    ).filter(
        OvertimeRequest.user_id == current_user.id,
        OvertimeRequest.status == 'approved',
        OvertimeRequest.date >= first_day
    ).first()
    
    return jsonify({
        'attendance': {
            'total_days': attendance_query.total or 0,
            'late_count': attendance_query.late_count or 0,
            'early_leave_count': attendance_query.early_leave_count or 0,
            'absent_count': attendance_query.absent_count or 0
        },
        'leave': {
            'total_requests': leave_query.total or 0,
            'total_days': leave_query.total_days or 0
        },
        'overtime': {
            'total_requests': overtime_query.total or 0,
            'total_hours': overtime_query.total_hours or 0
        }
    })

@main.route('/calendar')
@login_required
def calendar():
    return render_template('main/calendar.html')

@main.route('/calendar-events')
@login_required
def calendar_events():
    start_date_str = request.args.get('start')
    end_date_str = request.args.get('end')
    
    start_date = datetime.strptime(start_date_str[:10], '%Y-%m-%d').date() if start_date_str else date.today()
    end_date = datetime.strptime(end_date_str[:10], '%Y-%m-%d').date() if end_date_str else date.today()
    
    events = []
    
    attendance_records = AttendanceRecord.query.filter(
        AttendanceRecord.user_id == current_user.id,
        AttendanceRecord.date >= start_date,
        AttendanceRecord.date <= end_date
    ).all()
    
    for record in attendance_records:
        event_class = 'bg-primary'
        if record.is_absent:
            event_class = 'bg-danger'
        elif record.is_late or record.is_early_leave:
            event_class = 'bg-warning'
        elif record.has_exception and not record.exception_resolved:
            event_class = 'bg-info'
        
        events.append({
            'id': f'attendance-{record.id}',
            'title': f'考勤: {record.status}',
            'start': record.date.isoformat(),
            'allDay': True,
            'className': event_class,
            'type': 'attendance'
        })
    
    leaves = LeaveRequest.query.filter(
        LeaveRequest.user_id == current_user.id,
        LeaveRequest.status == 'approved',
        LeaveRequest.end_date >= start_date,
        LeaveRequest.start_date <= end_date
    ).all()
    
    for leave in leaves:
        events.append({
            'id': f'leave-{leave.id}',
            'title': f'请假: {leave.leave_type.name}',
            'start': leave.start_date.isoformat(),
            'end': (leave.end_date + timedelta(days=1)).isoformat(),
            'allDay': True,
            'className': 'bg-success',
            'type': 'leave'
        })
    
    overtimes = OvertimeRequest.query.filter(
        OvertimeRequest.user_id == current_user.id,
        OvertimeRequest.status == 'approved',
        OvertimeRequest.date >= start_date,
        OvertimeRequest.date <= end_date
    ).all()
    
    for ot in overtimes:
        events.append({
            'id': f'overtime-{ot.id}',
            'title': f'加班: {ot.total_hours}小时',
            'start': ot.date.isoformat(),
            'allDay': True,
            'className': 'bg-secondary',
            'type': 'overtime'
        })
    
    reservations = EquipmentReservation.query.filter(
        EquipmentReservation.user_id == current_user.id,
        EquipmentReservation.status.in_(['reserved', 'in_use', 'completed']),
        EquipmentReservation.reservation_date >= start_date,
        EquipmentReservation.reservation_date <= end_date
    ).all()
    
    for res in reservations:
        events.append({
            'id': f'reservation-{res.id}',
            'title': f'预约: {res.equipment.name}',
            'start': f'{res.reservation_date.isoformat()}T{res.start_time.isoformat()}',
            'end': f'{res.reservation_date.isoformat()}T{res.end_time.isoformat()}',
            'className': 'bg-info',
            'type': 'reservation'
        })
    
    return jsonify(events)

@main.route('/search')
@login_required
def search():
    query = request.args.get('q', '').strip()
    if not query or len(query) < 2:
        return jsonify({'results': []})
    
    results = []
    
    users = User.query.filter(
        db.or_(
            User.name.contains(query),
            User.username.contains(query),
            User.employee_id.contains(query)
        ),
        User.is_active == True
    ).limit(10).all()
    
    for u in users:
        results.append({
            'type': 'user',
            'id': u.id,
            'title': u.name,
            'subtitle': f'{u.employee_id} - {u.position}',
            'url': url_for('auth.edit_user', user_id=u.id)
        })
    
    departments = Department.query.filter(
        Department.name.contains(query)
    ).limit(5).all()
    
    for d in departments:
        results.append({
            'type': 'department',
            'id': d.id,
            'title': d.name,
            'subtitle': '部门',
            'url': url_for('auth.edit_department', dept_id=d.id)
        })
    
    return jsonify({'results': results, 'query': query})
