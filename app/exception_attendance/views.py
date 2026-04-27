from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
from app import db
from app.exception_attendance import exception_attendance
from app.auth.views import role_required
from app.models import (
    User, Department, ExceptionAttendance, AttendanceRecord,
    Notification
)
from app.services.duplicate_checker import SmartDuplicateChecker, DuplicateResolutionService

EXCEPTION_TYPES = [
    ('miss_check_in', '漏打卡（上班）'),
    ('miss_check_out', '漏打卡（下班）'),
    ('forgot_punch', '忘记打卡'),
    ('system_error', '系统故障'),
    ('equipment_failure', '设备故障'),
    ('network_issue', '网络问题'),
    ('other', '其他')
]

@exception_attendance.route('/my-requests')
@login_required
def my_requests():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    status = request.args.get('status')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = ExceptionAttendance.query.filter_by(user_id=current_user.id)
    
    if status:
        query = query.filter_by(status=status)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(ExceptionAttendance.date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(ExceptionAttendance.date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(ExceptionAttendance.date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    requests = pagination.items
    
    if request.is_json:
        return jsonify({
            'requests': [{
                'id': r.id,
                'exception_type': r.exception_type,
                'exception_type_name': dict(EXCEPTION_TYPES).get(r.exception_type, r.exception_type),
                'date': r.date.isoformat(),
                'description': r.description,
                'proof_url': r.proof_url,
                'is_duplicate': r.is_duplicate,
                'duplicate_of_id': r.duplicate_of_id,
                'status': r.status,
                'hr_comment': r.hr_comment,
                'correction_applied': r.correction_applied,
                'created_at': r.created_at.isoformat(),
                'reviewed_at': r.reviewed_at.isoformat() if r.reviewed_at else None
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('exception/my_requests.html',
                          requests=requests,
                          pagination=pagination,
                          exception_types=EXCEPTION_TYPES,
                          status=status,
                          start_date=start_date,
                          end_date=end_date)

@exception_attendance.route('/submit', methods=['GET', 'POST'])
@login_required
def submit_exception():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        try:
            exception_date = datetime.strptime(data['date'], '%Y-%m-%d').date()
        except (KeyError, ValueError):
            if request.is_json:
                return jsonify({'error': '请提供有效的日期'}), 400
            flash('请提供有效的日期', 'danger')
            return redirect(url_for('exception_attendance.submit_exception'))
        
        if exception_date > date.today():
            if request.is_json:
                return jsonify({'error': '不能提交未来日期的异常申请'}), 400
            flash('不能提交未来日期的异常申请', 'danger')
            return redirect(url_for('exception_attendance.submit_exception'))
        
        if date.today() - exception_date > timedelta(days=7):
            if request.is_json:
                return jsonify({'error': '异常申请需在7天内提交'}), 400
            flash('异常申请需在7天内提交', 'danger')
            return redirect(url_for('exception_attendance.submit_exception'))
        
        existing = ExceptionAttendance.query.filter_by(
            user_id=current_user.id,
            date=exception_date,
            exception_type=data['exception_type'],
            status='pending'
        ).first()
        
        if existing:
            if request.is_json:
                return jsonify({
                    'error': '该日期同一类型的异常申请已存在',
                    'existing_id': existing.id
                }), 400
            flash('该日期同一类型的异常申请已存在', 'danger')
            return redirect(url_for('exception_attendance.my_requests'))
        
        attendance_record = AttendanceRecord.query.filter_by(
            user_id=current_user.id,
            date=exception_date
        ).first()
        
        exception = ExceptionAttendance(
            user_id=current_user.id,
            attendance_record_id=attendance_record.id if attendance_record else None,
            exception_type=data['exception_type'],
            date=exception_date,
            description=data['description'],
            proof_url=data.get('proof_url'),
            is_duplicate=False,
            duplicate_of_id=None,
            status='pending'
        )
        
        db.session.add(exception)
        
        if attendance_record:
            attendance_record.has_exception = True
        
        db.session.commit()
        
        potential_duplicates = SmartDuplicateChecker.find_potential_duplicates(
            user_id=current_user.id,
            exception_date=exception_date,
            exception_type=data['exception_type'],
            description=data['description'],
            exclude_id=exception.id
        )
        
        is_duplicate = False
        duplicate_of = None
        duplicate_info = None
        
        if potential_duplicates:
            primary_duplicate = potential_duplicates[0]
            is_duplicate = primary_duplicate['is_duplicate']
            duplicate_of = ExceptionAttendance.query.get(primary_duplicate['existing_id'])
            duplicate_info = {
                'confidence': primary_duplicate['confidence'],
                'reasons': primary_duplicate['reasons']
            }
            
            if is_duplicate:
                exception.is_duplicate = True
                exception.duplicate_of_id = primary_duplicate['existing_id']
                db.session.commit()
        
        hr_users = User.query.filter_by(is_hr=True, is_active=True).all()
        for hr in hr_users:
            duplicate_warning = ''
            if is_duplicate and duplicate_info:
                duplicate_warning = f'【疑似重复申请，置信度：{duplicate_info["confidence"]:.0f}%】'
            
            notification = Notification(
                user_id=hr.id,
                notification_type='exception_pending',
                title='新的异常考勤申请待审核',
                message=f'员工 {current_user.name} 提交了异常考勤申请，日期：{exception_date.strftime("%Y-%m-%d")}，类型：{dict(EXCEPTION_TYPES).get(exception.exception_type, exception.exception_type)}。{duplicate_warning}',
                reference_id=exception.id,
                reference_type='exception'
            )
            db.session.add(notification)
        
        db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '异常考勤申请已提交',
                'request_id': exception.id,
                'is_duplicate': is_duplicate,
                'duplicate_of_id': duplicate_of.id if duplicate_of else None,
                'duplicate_info': duplicate_info,
                'potential_duplicates': [{
                    'id': d['existing_id'],
                    'date': d['existing_date'],
                    'type': d['existing_type'],
                    'confidence': d['confidence'],
                    'reasons': d['reasons']
                } for d in potential_duplicates]
            }), 201
        
        if is_duplicate:
            reasons = '、'.join(duplicate_info.get('reasons', [])) if duplicate_info else ''
            flash(f'异常考勤申请已提交，检测到可能存在重复申请（{reasons}）', 'warning')
        else:
            flash('异常考勤申请已提交，等待HR审核', 'info')
        return redirect(url_for('exception_attendance.my_requests'))
    
    attendance_records = AttendanceRecord.query.filter(
        AttendanceRecord.user_id == current_user.id,
        AttendanceRecord.date >= date.today() - timedelta(days=7),
        or_(
            AttendanceRecord.is_late == True,
            AttendanceRecord.is_early_leave == True,
            AttendanceRecord.is_absent == True,
            AttendanceRecord.check_in_time == None,
            AttendanceRecord.check_out_time == None
        )
    ).order_by(AttendanceRecord.date.desc()).all()
    
    return render_template('exception/submit_form.html',
                          exception_types=EXCEPTION_TYPES,
                          attendance_records=attendance_records)

@exception_attendance.route('/request/<int:request_id>')
@login_required
def request_detail(request_id):
    exception = ExceptionAttendance.query.get_or_404(request_id)
    
    if exception.user_id != current_user.id and not current_user.is_hr and not current_user.is_admin:
        if request.is_json:
            return jsonify({'error': '无权访问此申请'}), 403
        flash('无权访问此申请', 'danger')
        return redirect(url_for('exception_attendance.my_requests'))
    
    related_duplicates = []
    if exception.is_duplicate and exception.duplicate_of_id:
        original = ExceptionAttendance.query.get(exception.duplicate_of_id)
        if original:
            related_duplicates.append(original)
    
    duplicates = ExceptionAttendance.query.filter_by(
        duplicate_of_id=exception.id
    ).all()
    related_duplicates.extend(duplicates)
    
    if request.is_json:
        return jsonify({
            'id': exception.id,
            'user_id': exception.user_id,
            'user_name': exception.user.name,
            'employee_id': exception.user.employee_id,
            'department': exception.user.department.name if exception.user.department else None,
            'exception_type': exception.exception_type,
            'exception_type_name': dict(EXCEPTION_TYPES).get(exception.exception_type, exception.exception_type),
            'date': exception.date.isoformat(),
            'description': exception.description,
            'proof_url': exception.proof_url,
            'attendance_record_id': exception.attendance_record_id,
            'is_duplicate': exception.is_duplicate,
            'duplicate_of_id': exception.duplicate_of_id,
            'original_request': {
                'id': exception.duplicate_of.id,
                'status': exception.duplicate_of.status
            } if exception.duplicate_of else None,
            'status': exception.status,
            'hr_reviewer_id': exception.hr_reviewer_id,
            'hr_reviewer_name': exception.hr_reviewer.name if exception.hr_reviewer else None,
            'hr_comment': exception.hr_comment,
            'reviewed_at': exception.reviewed_at.isoformat() if exception.reviewed_at else None,
            'correction_applied': exception.correction_applied,
            'correction_details': exception.correction_details,
            'created_at': exception.created_at.isoformat(),
            'related_duplicates': [{
                'id': d.id,
                'exception_type': d.exception_type,
                'date': d.date.isoformat(),
                'status': d.status
            } for d in related_duplicates]
        })
    
    return render_template('exception/request_detail.html',
                          exception=exception,
                          related_duplicates=related_duplicates,
                          exception_types=EXCEPTION_TYPES)

@exception_attendance.route('/request/<int:request_id>/cancel', methods=['POST'])
@login_required
def cancel_request(request_id):
    exception = ExceptionAttendance.query.get_or_404(request_id)
    
    if exception.user_id != current_user.id:
        if request.is_json:
            return jsonify({'error': '只能取消自己的申请'}), 403
        flash('只能取消自己的申请', 'danger')
        return redirect(url_for('exception_attendance.my_requests'))
    
    if exception.status != 'pending':
        if request.is_json:
            return jsonify({'error': '只能取消待审批的申请'}), 400
        flash('只能取消待审批的申请', 'danger')
        return redirect(url_for('exception_attendance.my_requests'))
    
    exception.status = 'cancelled'
    db.session.commit()
    
    if exception.attendance_record_id:
        record = AttendanceRecord.query.get(exception.attendance_record_id)
        if record:
            other_pending = ExceptionAttendance.query.filter_by(
                attendance_record_id=exception.attendance_record_id,
                status='pending'
            ).filter(ExceptionAttendance.id != exception.id).first()
            if not other_pending:
                record.has_exception = False
                db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已取消'})
    
    flash('申请已取消', 'info')
    return redirect(url_for('exception_attendance.my_requests'))

@exception_attendance.route('/pending-approvals')
@login_required
@role_required('admin', 'hr')
def pending_approvals():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    department_id = request.args.get('department_id', type=int)
    exception_type = request.args.get('exception_type')
    has_duplicate = request.args.get('has_duplicate', type=bool)
    
    query = ExceptionAttendance.query.filter_by(status='pending')
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(ExceptionAttendance.user_id.in_(user_ids))
    
    if exception_type:
        query = query.filter_by(exception_type=exception_type)
    
    if has_duplicate is not None:
        query = query.filter_by(is_duplicate=has_duplicate)
    
    pagination = query.order_by(ExceptionAttendance.created_at.asc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    requests = pagination.items
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'requests': [{
                'id': r.id,
                'user_id': r.user_id,
                'user_name': r.user.name,
                'employee_id': r.user.employee_id,
                'department': r.user.department.name if r.user.department else None,
                'exception_type': r.exception_type,
                'exception_type_name': dict(EXCEPTION_TYPES).get(r.exception_type, r.exception_type),
                'date': r.date.isoformat(),
                'description': r.description,
                'is_duplicate': r.is_duplicate,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('exception/pending_approvals.html',
                          requests=requests,
                          pagination=pagination,
                          departments=departments,
                          exception_types=EXCEPTION_TYPES,
                          department_id=department_id,
                          exception_type=exception_type,
                          has_duplicate=has_duplicate)

@exception_attendance.route('/request/<int:request_id>/approve', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def approve_request(request_id):
    exception = ExceptionAttendance.query.get_or_404(request_id)
    
    if exception.status != 'pending':
        if request.is_json:
            return jsonify({'error': '该申请已经处理过'}), 400
        flash('该申请已经处理过', 'warning')
        return redirect(url_for('exception_attendance.pending_approvals'))
    
    data = request.form if request.form else request.json
    
    exception.status = 'approved'
    exception.hr_reviewer_id = current_user.id
    exception.hr_comment = data.get('comment')
    exception.reviewed_at = datetime.utcnow()
    
    correction_details = {}
    
    if exception.attendance_record_id:
        record = AttendanceRecord.query.get(exception.attendance_record_id)
        if record:
            record.exception_resolved = True
            
            if exception.exception_type == 'miss_check_in':
                if not record.check_in_time:
                    work_start = datetime.combine(record.date, datetime.strptime('09:00', '%H:%M').time())
                    record.check_in_time = work_start
                    record.is_late = False
                    correction_details['check_in'] = '已补录上班打卡时间为 09:00'
            
            elif exception.exception_type == 'miss_check_out':
                if not record.check_out_time:
                    work_end = datetime.combine(record.date, datetime.strptime('18:00', '%H:%M').time())
                    record.check_out_time = work_end
                    record.is_early_leave = False
                    correction_details['check_out'] = '已补录下班打卡时间为 18:00'
            
            elif exception.exception_type == 'forgot_punch':
                if not record.check_in_time:
                    work_start = datetime.combine(record.date, datetime.strptime('09:00', '%H:%M').time())
                    record.check_in_time = work_start
                    record.is_late = False
                    correction_details['check_in'] = '已补录上班打卡时间为 09:00'
                if not record.check_out_time:
                    work_end = datetime.combine(record.date, datetime.strptime('18:00', '%H:%M').time())
                    record.check_out_time = work_end
                    record.is_early_leave = False
                    correction_details['check_out'] = '已补录下班打卡时间为 18:00'
            
            if record.is_absent:
                record.is_absent = False
                correction_details['absent'] = '已修正旷工状态'
            
            if record.is_late:
                record.is_late = False
                correction_details['late'] = '已修正迟到状态'
            
            if record.is_early_leave:
                record.is_early_leave = False
                correction_details['early_leave'] = '已修正早退状态'
            
            record.status = 'normal'
            record.has_exception = True
            record.exception_resolved = True
            
            exception.correction_applied = True
            exception.correction_details = str(correction_details)
    
    db.session.commit()
    
    notification = Notification(
        user_id=exception.user_id,
        notification_type='exception_approved',
        title='异常考勤申请已批准',
        message=f'您的异常考勤申请（{exception.date.strftime("%Y-%m-%d")}）已被批准。{" 修正详情：" + str(correction_details) if correction_details else ""}',
        reference_id=exception.id,
        reference_type='exception'
    )
    db.session.add(notification)
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '申请已批准',
            'correction_applied': exception.correction_applied,
            'correction_details': correction_details
        })
    
    flash('申请已批准', 'success')
    return redirect(url_for('exception_attendance.pending_approvals'))

@exception_attendance.route('/request/<int:request_id>/reject', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def reject_request(request_id):
    exception = ExceptionAttendance.query.get_or_404(request_id)
    
    if exception.status != 'pending':
        if request.is_json:
            return jsonify({'error': '该申请已经处理过'}), 400
        flash('该申请已经处理过', 'warning')
        return redirect(url_for('exception_attendance.pending_approvals'))
    
    data = request.form if request.form else request.json
    
    if not data.get('comment'):
        if request.is_json:
            return jsonify({'error': '拒绝申请时请说明原因'}), 400
        flash('拒绝申请时请说明原因', 'danger')
        return redirect(url_for('exception_attendance.request_detail', request_id=request_id))
    
    exception.status = 'rejected'
    exception.hr_reviewer_id = current_user.id
    exception.hr_comment = data.get('comment')
    exception.reviewed_at = datetime.utcnow()
    
    if exception.attendance_record_id:
        record = AttendanceRecord.query.get(exception.attendance_record_id)
        if record:
            other_pending = ExceptionAttendance.query.filter_by(
                attendance_record_id=exception.attendance_record_id,
                status='pending'
            ).filter(ExceptionAttendance.id != exception.id).first()
            if not other_pending:
                record.has_exception = False
                db.session.commit()
    
    db.session.commit()
    
    notification = Notification(
        user_id=exception.user_id,
        notification_type='exception_rejected',
        title='异常考勤申请被拒绝',
        message=f'您的异常考勤申请（{exception.date.strftime("%Y-%m-%d")}）被拒绝。原因：{data.get("comment")}',
        reference_id=exception.id,
        reference_type='exception'
    )
    db.session.add(notification)
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已拒绝'})
    
    flash('申请已拒绝', 'warning')
    return redirect(url_for('exception_attendance.pending_approvals'))

@exception_attendance.route('/all-requests')
@login_required
@role_required('admin', 'hr')
def all_requests():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    user_id = request.args.get('user_id', type=int)
    department_id = request.args.get('department_id', type=int)
    status = request.args.get('status')
    exception_type = request.args.get('exception_type')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = ExceptionAttendance.query
    
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(ExceptionAttendance.user_id.in_(user_ids))
    
    if status:
        query = query.filter_by(status=status)
    
    if exception_type:
        query = query.filter_by(exception_type=exception_type)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(ExceptionAttendance.date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(ExceptionAttendance.date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(ExceptionAttendance.date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    requests = pagination.items
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'requests': [{
                'id': r.id,
                'user_id': r.user_id,
                'user_name': r.user.name,
                'employee_id': r.user.employee_id,
                'department': r.user.department.name if r.user.department else None,
                'exception_type': r.exception_type,
                'exception_type_name': dict(EXCEPTION_TYPES).get(r.exception_type, r.exception_type),
                'date': r.date.isoformat(),
                'is_duplicate': r.is_duplicate,
                'status': r.status,
                'hr_reviewer_name': r.hr_reviewer.name if r.hr_reviewer else None,
                'correction_applied': r.correction_applied,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('exception/all_requests.html',
                          requests=requests,
                          pagination=pagination,
                          departments=departments,
                          exception_types=EXCEPTION_TYPES,
                          user_id=user_id,
                          department_id=department_id,
                          status=status,
                          exception_type=exception_type,
                          start_date=start_date,
                          end_date=end_date)

@exception_attendance.route('/check-duplicates/<int:user_id>/<date_str>', methods=['GET'])
@login_required
def check_duplicates(user_id, date_str):
    try:
        check_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'error': '无效的日期格式'}), 400
    
    if current_user.id != user_id and not current_user.is_hr and not current_user.is_admin:
        return jsonify({'error': '无权检查其他用户的记录'}), 403
    
    existing = ExceptionAttendance.query.filter_by(
        user_id=user_id,
        date=check_date
    ).filter(ExceptionAttendance.status.in_(['pending', 'approved'])).all()
    
    return jsonify({
        'date': check_date.isoformat(),
        'user_id': user_id,
        'has_existing': len(existing) > 0,
        'existing_requests': [{
            'id': e.id,
            'exception_type': e.exception_type,
            'exception_type_name': dict(EXCEPTION_TYPES).get(e.exception_type, e.exception_type),
            'status': e.status,
            'created_at': e.created_at.isoformat()
        } for e in existing]
    })

@exception_attendance.route('/smart-check-duplicates', methods=['POST'])
@login_required
def smart_check_duplicates():
    data = request.json
    
    if not data:
        return jsonify({'error': '请提供请求数据'}), 400
    
    try:
        exception_date = datetime.strptime(data.get('date'), '%Y-%m-%d').date()
    except (ValueError, TypeError):
        exception_date = date.today()
    
    exception_type = data.get('exception_type', 'other')
    description = data.get('description', '')
    
    potential_duplicates = SmartDuplicateChecker.find_potential_duplicates(
        user_id=current_user.id,
        exception_date=exception_date,
        exception_type=exception_type,
        description=description
    )
    
    return jsonify({
        'success': True,
        'date': exception_date.isoformat(),
        'exception_type': exception_type,
        'has_potential_duplicates': len(potential_duplicates) > 0,
        'potential_duplicates': [{
            'id': d['existing_id'],
            'date': d['existing_date'],
            'type': d['existing_type'],
            'type_name': dict(EXCEPTION_TYPES).get(d['existing_type'], d['existing_type']),
            'description': d['existing_description'],
            'confidence': d['confidence'],
            'is_duplicate': d['is_duplicate'],
            'reasons': d['reasons']
        } for d in potential_duplicates]
    })

@exception_attendance.route('/admin/scan-duplicates', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def scan_all_duplicates():
    data = request.json or {}
    days_back = data.get('days_back', 7)
    
    duplicates = SmartDuplicateChecker.scan_all_for_duplicates(days_back=days_back)
    
    return jsonify({
        'success': True,
        'scanned_days': days_back,
        'duplicate_groups_found': len(duplicates),
        'duplicates': [{
            'exception1_id': d['exception1_id'],
            'exception2_id': d['exception2_id'],
            'user_id': d['user_id'],
            'user_name': d['user_name'],
            'confidence': d['confidence'],
            'reasons': d['reasons']
        } for d in duplicates]
    })

@exception_attendance.route('/admin/mark-as-duplicate', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def mark_as_duplicate():
    data = request.json
    
    if not data or 'duplicate_id' not in data or 'original_id' not in data:
        return jsonify({'error': '请提供 duplicate_id 和 original_id'}), 400
    
    result = DuplicateResolutionService.resolve_as_duplicate(
        duplicate_id=data['duplicate_id'],
        original_id=data['original_id'],
        resolver_id=current_user.id
    )
    
    if result.get('success'):
        return jsonify(result)
    else:
        return jsonify(result), 400

@exception_attendance.route('/admin/merge-duplicates', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def merge_duplicates():
    data = request.json
    
    if not data or 'primary_id' not in data or 'duplicate_ids' not in data:
        return jsonify({'error': '请提供 primary_id 和 duplicate_ids'}), 400
    
    result = DuplicateResolutionService.merge_duplicates(
        primary_id=data['primary_id'],
        duplicate_ids=data['duplicate_ids'],
        resolver_id=current_user.id
    )
    
    if result.get('success'):
        return jsonify(result)
    else:
        return jsonify(result), 400
