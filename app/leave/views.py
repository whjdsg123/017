from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta, time
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
from app import db
from app.leave import leave
from app.auth.views import role_required
from app.models import (
    User, Department, LeaveRequest, LeaveType, 
    Notification, AttendanceStatistics, AttendanceRecord
)

@leave.route('/types')
@login_required
def list_types():
    types = LeaveType.query.filter_by(is_active=True).all()
    
    if request.is_json:
        return jsonify({
            'types': [{
                'id': t.id,
                'name': t.name,
                'code': t.code,
                'description': t.description,
                'default_days': t.default_days,
                'is_paid': t.is_paid,
                'requires_approval': t.requires_approval
            } for t in types]
        })
    
    return jsonify({'types': [{'id': t.id, 'name': t.name} for t in types]})

@leave.route('/my-requests')
@login_required
def my_requests():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    status = request.args.get('status')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = LeaveRequest.query.filter_by(user_id=current_user.id)
    
    if status:
        query = query.filter_by(status=status)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(LeaveRequest.start_date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(LeaveRequest.start_date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(LeaveRequest.start_date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    requests = pagination.items
    
    if request.is_json:
        return jsonify({
            'requests': [{
                'id': r.id,
                'leave_type': r.leave_type.name,
                'leave_type_code': r.leave_type.code,
                'is_paid': r.leave_type.is_paid,
                'start_date': r.start_date.isoformat(),
                'end_date': r.end_date.isoformat(),
                'start_time': str(r.start_time) if r.start_time else None,
                'end_time': str(r.end_time) if r.end_time else None,
                'total_days': r.total_days,
                'total_hours': r.total_hours,
                'reason': r.reason,
                'status': r.status,
                'is_expired': r.is_expired,
                'reviewer_comment': r.reviewer_comment,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('leave/my_requests.html',
                          requests=requests,
                          pagination=pagination,
                          status=status,
                          start_date=start_date,
                          end_date=end_date)

@leave.route('/request', methods=['GET', 'POST'])
@login_required
def create_request():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        try:
            start_date = datetime.strptime(data['start_date'], '%Y-%m-%d').date()
            end_date = datetime.strptime(data['end_date'], '%Y-%m-%d').date()
        except (KeyError, ValueError):
            if request.is_json:
                return jsonify({'error': '请提供有效的日期'}), 400
            flash('请提供有效的日期', 'danger')
            return redirect(url_for('leave.create_request'))
        
        if end_date < start_date:
            if request.is_json:
                return jsonify({'error': '结束日期不能早于开始日期'}), 400
            flash('结束日期不能早于开始日期', 'danger')
            return redirect(url_for('leave.create_request'))
        
        if end_date < date.today():
            if request.is_json:
                return jsonify({'error': '不能申请过去日期的请假'}), 400
            flash('不能申请过去日期的请假', 'danger')
            return redirect(url_for('leave.create_request'))
        
        start_time = None
        end_time = None
        try:
            if data.get('start_time'):
                start_time = datetime.strptime(data['start_time'], '%H:%M').time()
            if data.get('end_time'):
                end_time = datetime.strptime(data['end_time'], '%H:%M').time()
        except ValueError:
            pass
        
        if start_date == end_date and start_time and end_time:
            if start_time >= end_time:
                if request.is_json:
                    return jsonify({'error': '结束时间必须晚于开始时间'}), 400
                flash('结束时间必须晚于开始时间', 'danger')
                return redirect(url_for('leave.create_request'))
            
            start_datetime = datetime.combine(start_date, start_time)
            end_datetime = datetime.combine(end_date, end_time)
            total_hours = (end_datetime - start_datetime).total_seconds() / 3600
            total_days = total_hours / 8
        else:
            delta = end_date - start_date
            total_days = delta.days + 1
            total_hours = total_days * 8
        
        overlapping = LeaveRequest.query.filter(
            LeaveRequest.user_id == current_user.id,
            LeaveRequest.status.in_(['pending', 'approved']),
            LeaveRequest.start_date <= end_date,
            LeaveRequest.end_date >= start_date
        ).first()
        
        if overlapping:
            if request.is_json:
                return jsonify({'error': '该时间段已有请假申请'}), 400
            flash('该时间段已有请假申请', 'danger')
            return redirect(url_for('leave.create_request'))
        
        leave_request = LeaveRequest(
            user_id=current_user.id,
            leave_type_id=int(data['leave_type_id']),
            start_date=start_date,
            end_date=end_date,
            start_time=start_time,
            end_time=end_time,
            total_days=total_days,
            total_hours=total_hours,
            reason=data['reason']
        )
        
        if current_user.department and current_user.department.manager:
            leave_type = LeaveType.query.get(int(data['leave_type_id']))
            if leave_type and leave_type.requires_approval:
                leave_request.status = 'pending'
            else:
                leave_request.status = 'approved'
        else:
            leave_request.status = 'approved'
        
        db.session.add(leave_request)
        db.session.commit()
        
        if leave_request.status == 'pending' and current_user.department and current_user.department.manager:
            notification = Notification(
                user_id=current_user.department.manager.id,
                notification_type='leave_pending',
                title='新的请假申请待审批',
                message=f'员工 {current_user.name} 提交了请假申请，类型：{leave_type.name}，时间：{start_date.strftime("%Y-%m-%d")} 至 {end_date.strftime("%Y-%m-%d")}。',
                reference_id=leave_request.id,
                reference_type='leave'
            )
            db.session.add(notification)
            db.session.commit()
        
        if leave_request.status == 'approved':
            year = start_date.year
            month = start_date.month
            stats = AttendanceStatistics.query.filter_by(
                user_id=current_user.id,
                year=year,
                month=month
            ).first()
            
            if stats:
                stats.leave_days += total_days
            else:
                stats = AttendanceStatistics(
                    user_id=current_user.id,
                    year=year,
                    month=month,
                    leave_days=total_days
                )
                db.session.add(stats)
            db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '请假申请已提交',
                'request_id': leave_request.id,
                'status': leave_request.status
            }), 201
        
        if leave_request.status == 'approved':
            flash('请假申请已自动批准', 'success')
        else:
            flash('请假申请已提交，等待审批', 'info')
        return redirect(url_for('leave.my_requests'))
    
    leave_types = LeaveType.query.filter_by(is_active=True).all()
    return render_template('leave/request_form.html', 
                          leave_types=leave_types, 
                          request=None)

@leave.route('/request/<int:request_id>')
@login_required
def request_detail(request_id):
    leave_request = LeaveRequest.query.get_or_404(request_id)
    
    if leave_request.user_id != current_user.id and not current_user.is_hr and not current_user.is_admin:
        if current_user.is_manager and current_user.department_id:
            user = User.query.get(leave_request.user_id)
            if not user or user.department_id != current_user.department_id:
                if request.is_json:
                    return jsonify({'error': '无权访问此申请'}), 403
                flash('无权访问此申请', 'danger')
                return redirect(url_for('leave.my_requests'))
        else:
            if request.is_json:
                return jsonify({'error': '无权访问此申请'}), 403
            flash('无权访问此申请', 'danger')
            return redirect(url_for('leave.my_requests'))
    
    if request.is_json:
        return jsonify({
            'id': leave_request.id,
            'user_id': leave_request.user_id,
            'user_name': leave_request.user.name,
            'employee_id': leave_request.user.employee_id,
            'leave_type': leave_request.leave_type.name,
            'leave_type_code': leave_request.leave_type.code,
            'is_paid': leave_request.leave_type.is_paid,
            'start_date': leave_request.start_date.isoformat(),
            'end_date': leave_request.end_date.isoformat(),
            'start_time': str(leave_request.start_time) if leave_request.start_time else None,
            'end_time': str(leave_request.end_time) if leave_request.end_time else None,
            'total_days': leave_request.total_days,
            'total_hours': leave_request.total_hours,
            'reason': leave_request.reason,
            'attachment_url': leave_request.attachment_url,
            'status': leave_request.status,
            'is_expired': leave_request.is_expired,
            'reviewer_id': leave_request.reviewer_id,
            'reviewer_name': leave_request.reviewer.name if leave_request.reviewer else None,
            'reviewer_comment': leave_request.reviewer_comment,
            'reviewed_at': leave_request.reviewed_at.isoformat() if leave_request.reviewed_at else None,
            'created_at': leave_request.created_at.isoformat()
        })
    
    return render_template('leave/request_detail.html', request=leave_request)

@leave.route('/request/<int:request_id>/cancel', methods=['POST'])
@login_required
def cancel_request(request_id):
    leave_request = LeaveRequest.query.get_or_404(request_id)
    
    if leave_request.user_id != current_user.id:
        if request.is_json:
            return jsonify({'error': '只能取消自己的申请'}), 403
        flash('只能取消自己的申请', 'danger')
        return redirect(url_for('leave.my_requests'))
    
    if leave_request.status not in ['pending', 'approved']:
        if request.is_json:
            return jsonify({'error': '该申请无法取消'}), 400
        flash('该申请无法取消', 'danger')
        return redirect(url_for('leave.my_requests'))
    
    if leave_request.start_date < date.today():
        if request.is_json:
            return jsonify({'error': '请假已开始，无法取消'}), 400
        flash('请假已开始，无法取消', 'danger')
        return redirect(url_for('leave.my_requests'))
    
    leave_request.status = 'cancelled'
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已取消'})
    
    flash('申请已取消', 'info')
    return redirect(url_for('leave.my_requests'))

@leave.route('/pending-approvals')
@login_required
@role_required('admin', 'hr', 'manager')
def pending_approvals():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    department_id = request.args.get('department_id', type=int)
    
    query = LeaveRequest.query.filter_by(status='pending')
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        if current_user.department_id:
            dept_users = User.query.filter_by(
                department_id=current_user.department_id,
                is_active=True
            ).all()
            user_ids = [u.id for u in dept_users]
            query = query.filter(LeaveRequest.user_id.in_(user_ids))
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(LeaveRequest.user_id.in_(user_ids))
    
    pagination = query.order_by(LeaveRequest.created_at.asc()).paginate(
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
                'leave_type': r.leave_type.name,
                'start_date': r.start_date.isoformat(),
                'end_date': r.end_date.isoformat(),
                'total_days': r.total_days,
                'reason': r.reason,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('leave/pending_approvals.html',
                          requests=requests,
                          pagination=pagination,
                          departments=departments,
                          department_id=department_id)

@leave.route('/request/<int:request_id>/approve', methods=['POST'])
@login_required
@role_required('admin', 'hr', 'manager')
def approve_request(request_id):
    leave_request = LeaveRequest.query.get_or_404(request_id)
    
    if leave_request.status != 'pending':
        if request.is_json:
            return jsonify({'error': '该申请已经处理过'}), 400
        flash('该申请已经处理过', 'warning')
        return redirect(url_for('leave.pending_approvals'))
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        user = User.query.get(leave_request.user_id)
        if user and user.department_id != current_user.department_id:
            if request.is_json:
                return jsonify({'error': '无权审批其他部门的申请'}), 403
            flash('无权审批其他部门的申请', 'danger')
            return redirect(url_for('leave.pending_approvals'))
    
    data = request.form if request.form else request.json
    
    leave_request.status = 'approved'
    leave_request.reviewer_id = current_user.id
    leave_request.reviewer_comment = data.get('comment')
    leave_request.reviewed_at = datetime.utcnow()
    
    db.session.commit()
    
    notification = Notification(
        user_id=leave_request.user_id,
        notification_type='leave_approved',
        title='请假申请已批准',
        message=f'您的请假申请（{leave_request.leave_type.name}，{leave_request.start_date.strftime("%Y-%m-%d")} 至 {leave_request.end_date.strftime("%Y-%m-%d")}）已被批准。',
        reference_id=leave_request.id,
        reference_type='leave'
    )
    db.session.add(notification)
    db.session.commit()
    
    year = leave_request.start_date.year
    month = leave_request.start_date.month
    stats = AttendanceStatistics.query.filter_by(
        user_id=leave_request.user_id,
        year=year,
        month=month
    ).first()
    
    if stats:
        stats.leave_days += leave_request.total_days
    else:
        stats = AttendanceStatistics(
            user_id=leave_request.user_id,
            year=year,
            month=month,
            leave_days=leave_request.total_days
        )
        db.session.add(stats)
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已批准'})
    
    flash('申请已批准', 'success')
    return redirect(url_for('leave.pending_approvals'))

@leave.route('/request/<int:request_id>/reject', methods=['POST'])
@login_required
@role_required('admin', 'hr', 'manager')
def reject_request(request_id):
    leave_request = LeaveRequest.query.get_or_404(request_id)
    
    if leave_request.status != 'pending':
        if request.is_json:
            return jsonify({'error': '该申请已经处理过'}), 400
        flash('该申请已经处理过', 'warning')
        return redirect(url_for('leave.pending_approvals'))
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        user = User.query.get(leave_request.user_id)
        if user and user.department_id != current_user.department_id:
            if request.is_json:
                return jsonify({'error': '无权审批其他部门的申请'}), 403
            flash('无权审批其他部门的申请', 'danger')
            return redirect(url_for('leave.pending_approvals'))
    
    data = request.form if request.form else request.json
    
    if not data.get('comment'):
        if request.is_json:
            return jsonify({'error': '拒绝申请时请说明原因'}), 400
        flash('拒绝申请时请说明原因', 'danger')
        return redirect(url_for('leave.request_detail', request_id=request_id))
    
    leave_request.status = 'rejected'
    leave_request.reviewer_id = current_user.id
    leave_request.reviewer_comment = data.get('comment')
    leave_request.reviewed_at = datetime.utcnow()
    
    db.session.commit()
    
    notification = Notification(
        user_id=leave_request.user_id,
        notification_type='leave_rejected',
        title='请假申请被拒绝',
        message=f'您的请假申请（{leave_request.start_date.strftime("%Y-%m-%d")}）被拒绝。原因：{data.get("comment")}',
        reference_id=leave_request.id,
        reference_type='leave'
    )
    db.session.add(notification)
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已拒绝'})
    
    flash('申请已拒绝', 'warning')
    return redirect(url_for('leave.pending_approvals'))

@leave.route('/all-requests')
@login_required
@role_required('admin', 'hr')
def all_requests():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    user_id = request.args.get('user_id', type=int)
    department_id = request.args.get('department_id', type=int)
    status = request.args.get('status')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = LeaveRequest.query
    
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(LeaveRequest.user_id.in_(user_ids))
    
    if status:
        query = query.filter_by(status=status)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(LeaveRequest.start_date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(LeaveRequest.start_date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(LeaveRequest.start_date.desc()).paginate(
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
                'leave_type': r.leave_type.name,
                'start_date': r.start_date.isoformat(),
                'end_date': r.end_date.isoformat(),
                'total_days': r.total_days,
                'status': r.status,
                'is_expired': r.is_expired,
                'reviewer_name': r.reviewer.name if r.reviewer else None,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('leave/all_requests.html',
                          requests=requests,
                          pagination=pagination,
                          departments=departments,
                          user_id=user_id,
                          department_id=department_id,
                          status=status,
                          start_date=start_date,
                          end_date=end_date)

@leave.route('/check-expired', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def check_expired():
    today = date.today()
    
    pending_requests = LeaveRequest.query.filter(
        LeaveRequest.status == 'pending',
        LeaveRequest.end_date < today,
        LeaveRequest.is_expired == False
    ).all()
    
    expired_count = 0
    for req in pending_requests:
        req.is_expired = True
        
        notification = Notification(
            user_id=req.user_id,
            notification_type='leave_expired',
            title='请假申请已过期',
            message=f'您的请假申请（{req.start_date.strftime("%Y-%m-%d")} 至 {req.end_date.strftime("%Y-%m-%d")}）已过期未审批。',
            reference_id=req.id,
            reference_type='leave'
        )
        db.session.add(notification)
        expired_count += 1
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'expired_count': expired_count,
        'message': f'已标记 {expired_count} 个过期请假申请'
    })
