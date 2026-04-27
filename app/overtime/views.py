from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta, time
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
from app import db
from app.overtime import overtime
from app.auth.views import role_required
from app.models import (
    User, Department, OvertimeRequest, OvertimeType, 
    Notification, EquipmentReservation, AttendanceStatistics
)

@overtime.route('/types')
@login_required
def list_types():
    types = OvertimeType.query.filter_by(is_active=True).all()
    
    if request.is_json:
        return jsonify({
            'types': [{
                'id': t.id,
                'name': t.name,
                'code': t.code,
                'description': t.description,
                'pay_rate': t.pay_rate
            } for t in types]
        })
    
    return jsonify({'types': [{'id': t.id, 'name': t.name} for t in types]})

@overtime.route('/my-requests')
@login_required
def my_requests():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    status = request.args.get('status')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = OvertimeRequest.query.filter_by(user_id=current_user.id)
    
    if status:
        query = query.filter_by(status=status)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(OvertimeRequest.date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(OvertimeRequest.date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(OvertimeRequest.date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    requests = pagination.items
    
    if request.is_json:
        return jsonify({
            'requests': [{
                'id': r.id,
                'overtime_type': r.overtime_type.name,
                'date': r.date.isoformat(),
                'start_time': str(r.start_time),
                'end_time': str(r.end_time),
                'total_hours': r.total_hours,
                'reason': r.reason,
                'project_name': r.project_name,
                'status': r.status,
                'reviewer_comment': r.reviewer_comment,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('overtime/my_requests.html',
                          requests=requests,
                          pagination=pagination,
                          status=status,
                          start_date=start_date,
                          end_date=end_date)

@overtime.route('/request', methods=['GET', 'POST'])
@login_required
def create_request():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        try:
            ot_date = datetime.strptime(data['date'], '%Y-%m-%d').date()
        except (KeyError, ValueError):
            if request.is_json:
                return jsonify({'error': '请提供有效的日期'}), 400
            flash('请提供有效的日期', 'danger')
            return redirect(url_for('overtime.create_request'))
        
        if ot_date < date.today():
            if request.is_json:
                return jsonify({'error': '不能申请过去日期的加班'}), 400
            flash('不能申请过去日期的加班', 'danger')
            return redirect(url_for('overtime.create_request'))
        
        try:
            start_time = datetime.strptime(data['start_time'], '%H:%M').time()
            end_time = datetime.strptime(data['end_time'], '%H:%M').time()
        except (KeyError, ValueError):
            if request.is_json:
                return jsonify({'error': '请提供有效的时间'}), 400
            flash('请提供有效的时间', 'danger')
            return redirect(url_for('overtime.create_request'))
        
        if start_time >= end_time:
            if request.is_json:
                return jsonify({'error': '结束时间必须晚于开始时间'}), 400
            flash('结束时间必须晚于开始时间', 'danger')
            return redirect(url_for('overtime.create_request'))
        
        start_datetime = datetime.combine(ot_date, start_time)
        end_datetime = datetime.combine(ot_date, end_time)
        total_hours = (end_datetime - start_datetime).total_seconds() / 3600
        
        if total_hours < 0.5:
            if request.is_json:
                return jsonify({'error': '加班时长最少为30分钟'}), 400
            flash('加班时长最少为30分钟', 'danger')
            return redirect(url_for('overtime.create_request'))
        
        existing = OvertimeRequest.query.filter(
            OvertimeRequest.user_id == current_user.id,
            OvertimeRequest.date == ot_date,
            OvertimeRequest.status.in_(['pending', 'approved'])
        ).first()
        
        if existing:
            if request.is_json:
                return jsonify({'error': '该日期已有未处理或已批准的加班申请'}), 400
            flash('该日期已有未处理或已批准的加班申请', 'danger')
            return redirect(url_for('overtime.create_request'))
        
        ot_request = OvertimeRequest(
            user_id=current_user.id,
            overtime_type_id=int(data['overtime_type_id']),
            date=ot_date,
            start_time=start_time,
            end_time=end_time,
            total_hours=total_hours,
            reason=data['reason'],
            project_name=data.get('project_name')
        )
        
        db.session.add(ot_request)
        db.session.commit()
        
        if current_user.department and current_user.department.manager:
            notification = Notification(
                user_id=current_user.department.manager.id,
                notification_type='overtime_pending',
                title='新的加班申请待审批',
                message=f'员工 {current_user.name} 提交了加班申请，日期：{ot_date.strftime("%Y-%m-%d")}，时长：{total_hours}小时。',
                reference_id=ot_request.id,
                reference_type='overtime'
            )
            db.session.add(notification)
            db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '加班申请已提交',
                'request_id': ot_request.id
            }), 201
        
        flash('加班申请已提交', 'success')
        return redirect(url_for('overtime.my_requests'))
    
    overtime_types = OvertimeType.query.filter_by(is_active=True).all()
    return render_template('overtime/request_form.html', 
                          overtime_types=overtime_types, 
                          request=None)

@overtime.route('/request/<int:request_id>')
@login_required
def request_detail(request_id):
    ot_request = OvertimeRequest.query.get_or_404(request_id)
    
    if ot_request.user_id != current_user.id and not current_user.is_hr and not current_user.is_admin:
        if current_user.is_manager and current_user.department_id:
            user = User.query.get(ot_request.user_id)
            if not user or user.department_id != current_user.department_id:
                if request.is_json:
                    return jsonify({'error': '无权访问此申请'}), 403
                flash('无权访问此申请', 'danger')
                return redirect(url_for('overtime.my_requests'))
        else:
            if request.is_json:
                return jsonify({'error': '无权访问此申请'}), 403
            flash('无权访问此申请', 'danger')
            return redirect(url_for('overtime.my_requests'))
    
    if request.is_json:
        return jsonify({
            'id': ot_request.id,
            'user_id': ot_request.user_id,
            'user_name': ot_request.user.name,
            'employee_id': ot_request.user.employee_id,
            'overtime_type': ot_request.overtime_type.name,
            'overtime_type_code': ot_request.overtime_type.code,
            'pay_rate': ot_request.overtime_type.pay_rate,
            'date': ot_request.date.isoformat(),
            'start_time': str(ot_request.start_time),
            'end_time': str(ot_request.end_time),
            'total_hours': ot_request.total_hours,
            'reason': ot_request.reason,
            'project_name': ot_request.project_name,
            'status': ot_request.status,
            'reviewer_id': ot_request.reviewer_id,
            'reviewer_name': ot_request.reviewer.name if ot_request.reviewer else None,
            'reviewer_comment': ot_request.reviewer_comment,
            'reviewed_at': ot_request.reviewed_at.isoformat() if ot_request.reviewed_at else None,
            'created_at': ot_request.created_at.isoformat()
        })
    
    return render_template('overtime/request_detail.html', request=ot_request)

@overtime.route('/request/<int:request_id>/cancel', methods=['POST'])
@login_required
def cancel_request(request_id):
    ot_request = OvertimeRequest.query.get_or_404(request_id)
    
    if ot_request.user_id != current_user.id:
        if request.is_json:
            return jsonify({'error': '只能取消自己的申请'}), 403
        flash('只能取消自己的申请', 'danger')
        return redirect(url_for('overtime.my_requests'))
    
    if ot_request.status != 'pending':
        if request.is_json:
            return jsonify({'error': '只能取消待审批的申请'}), 400
        flash('只能取消待审批的申请', 'danger')
        return redirect(url_for('overtime.my_requests'))
    
    ot_request.status = 'cancelled'
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已取消'})
    
    flash('申请已取消', 'info')
    return redirect(url_for('overtime.my_requests'))

@overtime.route('/pending-approvals')
@login_required
@role_required('admin', 'hr', 'manager')
def pending_approvals():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    department_id = request.args.get('department_id', type=int)
    
    query = OvertimeRequest.query.filter_by(status='pending')
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        if current_user.department_id:
            dept_users = User.query.filter_by(
                department_id=current_user.department_id,
                is_active=True
            ).all()
            user_ids = [u.id for u in dept_users]
            query = query.filter(OvertimeRequest.user_id.in_(user_ids))
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(OvertimeRequest.user_id.in_(user_ids))
    
    pagination = query.order_by(OvertimeRequest.created_at.asc()).paginate(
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
                'overtime_type': r.overtime_type.name,
                'date': r.date.isoformat(),
                'start_time': str(r.start_time),
                'end_time': str(r.end_time),
                'total_hours': r.total_hours,
                'reason': r.reason,
                'project_name': r.project_name,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('overtime/pending_approvals.html',
                          requests=requests,
                          pagination=pagination,
                          departments=departments,
                          department_id=department_id)

@overtime.route('/request/<int:request_id>/approve', methods=['POST'])
@login_required
@role_required('admin', 'hr', 'manager')
def approve_request(request_id):
    ot_request = OvertimeRequest.query.get_or_404(request_id)
    
    if ot_request.status != 'pending':
        if request.is_json:
            return jsonify({'error': '该申请已经处理过'}), 400
        flash('该申请已经处理过', 'warning')
        return redirect(url_for('overtime.pending_approvals'))
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        user = User.query.get(ot_request.user_id)
        if user and user.department_id != current_user.department_id:
            if request.is_json:
                return jsonify({'error': '无权审批其他部门的申请'}), 403
            flash('无权审批其他部门的申请', 'danger')
            return redirect(url_for('overtime.pending_approvals'))
    
    data = request.form if request.form else request.json
    
    ot_request.status = 'approved'
    ot_request.reviewer_id = current_user.id
    ot_request.reviewer_comment = data.get('comment')
    ot_request.reviewed_at = datetime.utcnow()
    
    db.session.commit()
    
    notification = Notification(
        user_id=ot_request.user_id,
        notification_type='overtime_approved',
        title='加班申请已批准',
        message=f'您的加班申请（{ot_request.date.strftime("%Y-%m-%d")}，{ot_request.total_hours}小时）已被批准。',
        reference_id=ot_request.id,
        reference_type='overtime'
    )
    db.session.add(notification)
    db.session.commit()
    
    year = ot_request.date.year
    month = ot_request.date.month
    stats = AttendanceStatistics.query.filter_by(
        user_id=ot_request.user_id,
        year=year,
        month=month
    ).first()
    
    if stats:
        stats.overtime_hours += ot_request.total_hours
    else:
        stats = AttendanceStatistics(
            user_id=ot_request.user_id,
            year=year,
            month=month,
            overtime_hours=ot_request.total_hours
        )
        db.session.add(stats)
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已批准'})
    
    flash('申请已批准', 'success')
    return redirect(url_for('overtime.pending_approvals'))

@overtime.route('/request/<int:request_id>/reject', methods=['POST'])
@login_required
@role_required('admin', 'hr', 'manager')
def reject_request(request_id):
    ot_request = OvertimeRequest.query.get_or_404(request_id)
    
    if ot_request.status != 'pending':
        if request.is_json:
            return jsonify({'error': '该申请已经处理过'}), 400
        flash('该申请已经处理过', 'warning')
        return redirect(url_for('overtime.pending_approvals'))
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        user = User.query.get(ot_request.user_id)
        if user and user.department_id != current_user.department_id:
            if request.is_json:
                return jsonify({'error': '无权审批其他部门的申请'}), 403
            flash('无权审批其他部门的申请', 'danger')
            return redirect(url_for('overtime.pending_approvals'))
    
    data = request.form if request.form else request.json
    
    if not data.get('comment'):
        if request.is_json:
            return jsonify({'error': '拒绝申请时请说明原因'}), 400
        flash('拒绝申请时请说明原因', 'danger')
        return redirect(url_for('overtime.request_detail', request_id=request_id))
    
    ot_request.status = 'rejected'
    ot_request.reviewer_id = current_user.id
    ot_request.reviewer_comment = data.get('comment')
    ot_request.reviewed_at = datetime.utcnow()
    
    db.session.commit()
    
    notification = Notification(
        user_id=ot_request.user_id,
        notification_type='overtime_rejected',
        title='加班申请被拒绝',
        message=f'您的加班申请（{ot_request.date.strftime("%Y-%m-%d")}）被拒绝。原因：{data.get("comment")}',
        reference_id=ot_request.id,
        reference_type='overtime'
    )
    db.session.add(notification)
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '申请已拒绝'})
    
    flash('申请已拒绝', 'warning')
    return redirect(url_for('overtime.pending_approvals'))

@overtime.route('/all-requests')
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
    
    query = OvertimeRequest.query
    
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    if department_id:
        dept_users = User.query.filter_by(department_id=department_id).all()
        user_ids = [u.id for u in dept_users]
        query = query.filter(OvertimeRequest.user_id.in_(user_ids))
    
    if status:
        query = query.filter_by(status=status)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(OvertimeRequest.date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(OvertimeRequest.date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(OvertimeRequest.date.desc()).paginate(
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
                'overtime_type': r.overtime_type.name,
                'date': r.date.isoformat(),
                'start_time': str(r.start_time),
                'end_time': str(r.end_time),
                'total_hours': r.total_hours,
                'status': r.status,
                'reviewer_name': r.reviewer.name if r.reviewer else None,
                'created_at': r.created_at.isoformat()
            } for r in requests],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('overtime/all_requests.html',
                          requests=requests,
                          pagination=pagination,
                          departments=departments,
                          user_id=user_id,
                          department_id=department_id,
                          status=status,
                          start_date=start_date,
                          end_date=end_date)
