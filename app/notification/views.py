from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from flask_mail import Message
from datetime import datetime, date, timedelta, time
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
from app import db, mail
from app.notification import notification
from app.auth.views import role_required
from app.models import (
    User, Department, Notification, InternalMessage,
    AttendanceRecord, LeaveRequest, OvertimeRequest,
    ExceptionAttendance
)

NOTIFICATION_TYPES = {
    'late_alert': {'name': '迟到提醒', 'icon': 'warning', 'color': 'warning'},
    'early_leave_alert': {'name': '早退提醒', 'icon': 'warning', 'color': 'warning'},
    'overtime_pending': {'name': '加班待批', 'icon': 'clock', 'color': 'info'},
    'overtime_approved': {'name': '加班批准', 'icon': 'check-circle', 'color': 'success'},
    'overtime_rejected': {'name': '加班拒绝', 'icon': 'times-circle', 'color': 'danger'},
    'leave_pending': {'name': '请假待批', 'icon': 'calendar', 'color': 'info'},
    'leave_approved': {'name': '请假批准', 'icon': 'check-circle', 'color': 'success'},
    'leave_rejected': {'name': '请假拒绝', 'icon': 'times-circle', 'color': 'danger'},
    'leave_expired': {'name': '请假过期', 'icon': 'exclamation-triangle', 'color': 'danger'},
    'exception_pending': {'name': '异常待审', 'icon': 'question-circle', 'color': 'info'},
    'exception_approved': {'name': '异常批准', 'icon': 'check-circle', 'color': 'success'},
    'exception_rejected': {'name': '异常拒绝', 'icon': 'times-circle', 'color': 'danger'},
    'reservation_confirmed': {'name': '预约确认', 'icon': 'calendar-check', 'color': 'success'},
    'reservation_authorized': {'name': '预约授权', 'icon': 'key', 'color': 'info'},
    'bonus_granted': {'name': '奖金发放', 'icon': 'gift', 'color': 'success'},
    'system_message': {'name': '系统消息', 'icon': 'info-circle', 'color': 'primary'},
}

@notification.route('/')
@login_required
def my_notifications():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    unread_only = request.args.get('unread_only', type=bool, default=False)
    notification_type = request.args.get('type')
    
    query = Notification.query.filter_by(user_id=current_user.id)
    
    if unread_only:
        query = query.filter_by(is_read=False)
    
    if notification_type:
        query = query.filter_by(notification_type=notification_type)
    
    pagination = query.order_by(Notification.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    notifications = pagination.items
    
    unread_count = Notification.query.filter_by(
        user_id=current_user.id,
        is_read=False
    ).count()
    
    if request.is_json:
        return jsonify({
            'notifications': [{
                'id': n.id,
                'notification_type': n.notification_type,
                'type_name': NOTIFICATION_TYPES.get(n.notification_type, {}).get('name', n.notification_type),
                'type_icon': NOTIFICATION_TYPES.get(n.notification_type, {}).get('icon', 'bell'),
                'type_color': NOTIFICATION_TYPES.get(n.notification_type, {}).get('color', 'primary'),
                'title': n.title,
                'message': n.message,
                'reference_id': n.reference_id,
                'reference_type': n.reference_type,
                'is_read': n.is_read,
                'read_at': n.read_at.isoformat() if n.read_at else None,
                'email_sent': n.email_sent,
                'created_at': n.created_at.isoformat()
            } for n in notifications],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page,
            'unread_count': unread_count
        })
    
    return render_template('notification/list.html',
                          notifications=notifications,
                          pagination=pagination,
                          unread_count=unread_count,
                          unread_only=unread_only,
                          notification_type=notification_type,
                          notification_types=NOTIFICATION_TYPES)

@notification.route('/unread-count')
@login_required
def unread_count():
    count = Notification.query.filter_by(
        user_id=current_user.id,
        is_read=False
    ).count()
    
    return jsonify({
        'success': True,
        'unread_count': count
    })

@notification.route('/<int:notification_id>')
@login_required
def notification_detail(notification_id):
    notif = Notification.query.get_or_404(notification_id)
    
    if notif.user_id != current_user.id and not current_user.is_admin:
        if request.is_json:
            return jsonify({'error': '无权访问此通知'}), 403
        flash('无权访问此通知', 'danger')
        return redirect(url_for('notification.my_notifications'))
    
    if not notif.is_read:
        notif.mark_as_read()
        db.session.commit()
    
    related_url = None
    if notif.reference_type and notif.reference_id:
        if notif.reference_type == 'overtime':
            related_url = url_for('overtime.request_detail', request_id=notif.reference_id)
        elif notif.reference_type == 'leave':
            related_url = url_for('leave.request_detail', request_id=notif.reference_id)
        elif notif.reference_type == 'exception':
            related_url = url_for('exception_attendance.request_detail', request_id=notif.reference_id)
        elif notif.reference_type == 'reservation':
            related_url = url_for('equipment.reservation_detail', reservation_id=notif.reference_id)
        elif notif.reference_type == 'budget':
            related_url = url_for('budget.budget_detail', budget_id=notif.reference_id)
    
    if request.is_json:
        return jsonify({
            'id': notif.id,
            'notification_type': notif.notification_type,
            'type_name': NOTIFICATION_TYPES.get(notif.notification_type, {}).get('name', notif.notification_type),
            'title': notif.title,
            'message': notif.message,
            'reference_id': notif.reference_id,
            'reference_type': notif.reference_type,
            'related_url': related_url,
            'is_read': notif.is_read,
            'read_at': notif.read_at.isoformat() if notif.read_at else None,
            'email_sent': notif.email_sent,
            'created_at': notif.created_at.isoformat()
        })
    
    return render_template('notification/detail.html',
                          notification=notif,
                          related_url=related_url,
                          notification_types=NOTIFICATION_TYPES)

@notification.route('/<int:notification_id>/mark-read', methods=['POST'])
@login_required
def mark_as_read(notification_id):
    notif = Notification.query.get_or_404(notification_id)
    
    if notif.user_id != current_user.id and not current_user.is_admin:
        if request.is_json:
            return jsonify({'error': '无权操作此通知'}), 403
        flash('无权操作此通知', 'danger')
        return redirect(url_for('notification.my_notifications'))
    
    if not notif.is_read:
        notif.mark_as_read()
        db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '已标记为已读'})
    
    flash('已标记为已读', 'info')
    return redirect(url_for('notification.notification_detail', notification_id=notification_id))

@notification.route('/mark-all-read', methods=['POST'])
@login_required
def mark_all_as_read():
    unread_notifications = Notification.query.filter_by(
        user_id=current_user.id,
        is_read=False
    ).all()
    
    count = 0
    for notif in unread_notifications:
        notif.mark_as_read()
        count += 1
    
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': f'已标记 {count} 条通知为已读',
            'count': count
        })
    
    flash(f'已标记 {count} 条通知为已读', 'info')
    return redirect(url_for('notification.my_notifications'))

@notification.route('/internal-messages')
@login_required
def internal_messages():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    folder = request.args.get('folder', 'inbox')
    
    if folder == 'inbox':
        query = InternalMessage.query.filter_by(
            recipient_id=current_user.id,
            recipient_type='user'
        )
    elif folder == 'sent':
        query = InternalMessage.query.filter_by(sender_id=current_user.id)
    else:
        query = InternalMessage.query.filter_by(
            recipient_id=current_user.id,
            recipient_type='user'
        )
    
    pagination = query.order_by(InternalMessage.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    messages = pagination.items
    
    unread_inbox_count = InternalMessage.query.filter_by(
        recipient_id=current_user.id,
        recipient_type='user',
        is_read=False
    ).count()
    
    if request.is_json:
        return jsonify({
            'folder': folder,
            'messages': [{
                'id': m.id,
                'sender_name': m.sender.name,
                'recipient_id': m.recipient_id,
                'subject': m.subject,
                'content': m.content[:100] + '...' if len(m.content) > 100 else m.content,
                'is_read': m.is_read,
                'is_important': m.is_important,
                'created_at': m.created_at.isoformat()
            } for m in messages],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page,
            'unread_inbox_count': unread_inbox_count
        })
    
    return render_template('notification/internal_messages.html',
                          messages=messages,
                          pagination=pagination,
                          folder=folder,
                          unread_inbox_count=unread_inbox_count)

@notification.route('/internal-messages/send', methods=['GET', 'POST'])
@login_required
def send_internal_message():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        recipient_id = data.get('recipient_id', type=int)
        recipient_type = data.get('recipient_type', 'user')
        
        if not recipient_id:
            if request.is_json:
                return jsonify({'error': '请选择收件人'}), 400
            flash('请选择收件人', 'danger')
            return redirect(url_for('notification.send_internal_message'))
        
        message = InternalMessage(
            sender_id=current_user.id,
            recipient_id=recipient_id,
            recipient_type=recipient_type,
            subject=data['subject'],
            content=data['content'],
            is_important=data.get('is_important', False)
        )
        
        db.session.add(message)
        db.session.commit()
        
        notification = Notification(
            user_id=recipient_id,
            notification_type='system_message',
            title='您有新的站内信',
            message=f'来自 {current_user.name} 的站内信：{data["subject"]}',
            reference_id=message.id,
            reference_type='internal_message'
        )
        db.session.add(notification)
        db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '站内信发送成功',
                'message_id': message.id
            }), 201
        
        flash('站内信发送成功', 'success')
        return redirect(url_for('notification.internal_messages', folder='sent'))
    
    users = User.query.filter_by(is_active=True).all()
    departments = Department.query.all()
    
    return render_template('notification/send_message.html',
                          users=users,
                          departments=departments)

@notification.route('/internal-messages/<int:message_id>')
@login_required
def view_internal_message(message_id):
    message = InternalMessage.query.get_or_404(message_id)
    
    is_recipient = (message.recipient_id == current_user.id and message.recipient_type == 'user')
    is_sender = (message.sender_id == current_user.id)
    is_admin = current_user.is_admin
    
    if not is_recipient and not is_sender and not is_admin:
        if request.is_json:
            return jsonify({'error': '无权访问此消息'}), 403
        flash('无权访问此消息', 'danger')
        return redirect(url_for('notification.internal_messages'))
    
    if is_recipient and not message.is_read:
        message.is_read = True
        message.read_at = datetime.utcnow()
        db.session.commit()
    
    if request.is_json:
        return jsonify({
            'id': message.id,
            'sender_name': message.sender.name,
            'sender_email': message.sender.email,
            'recipient_id': message.recipient_id,
            'recipient_type': message.recipient_type,
            'subject': message.subject,
            'content': message.content,
            'is_read': message.is_read,
            'is_important': message.is_important,
            'read_at': message.read_at.isoformat() if message.read_at else None,
            'created_at': message.created_at.isoformat()
        })
    
    return render_template('notification/view_message.html', message=message)

@notification.route('/alerts/absenteeism', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'hr', 'manager')
def absenteeism_alerts():
    if request.method == 'POST':
        threshold_days = request.args.get('threshold', 2, type=int)
        start_date_str = request.args.get('start_date')
        
        today = date.today()
        start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else today - timedelta(days=7)
        
        alert_users = []
        
        users = User.query.filter_by(is_active=True).all()
        
        for user in users:
            if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
                if user.department_id != current_user.department_id:
                    continue
            
            absent_count = AttendanceRecord.query.filter(
                AttendanceRecord.user_id == user.id,
                AttendanceRecord.date >= start_date,
                AttendanceRecord.date <= today,
                AttendanceRecord.is_absent == True
            ).count()
            
            if absent_count >= threshold_days:
                alert_users.append({
                    'user': user,
                    'absent_count': absent_count,
                    'period_start': start_date,
                    'period_end': today
                })
                
                notification = Notification(
                    user_id=user.id,
                    notification_type='late_alert',
                    title='缺勤预警',
                    message=f'您在 {start_date.strftime("%Y-%m-%d")} 至 {today.strftime("%Y-%m-%d")} 期间累计缺勤 {absent_count} 天，请注意考勤纪律。'
                )
                db.session.add(notification)
        
        db.session.commit()
        
        return jsonify({
            'success': True,
            'alert_count': len(alert_users),
            'threshold_days': threshold_days,
            'alerts': [{
                'user_id': a['user'].id,
                'user_name': a['user'].name,
                'employee_id': a['user'].employee_id,
                'absent_count': a['absent_count']
            } for a in alert_users]
        })
    
    threshold_days = request.args.get('threshold', 2, type=int)
    start_date_str = request.args.get('start_date')
    
    today = date.today()
    start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date() if start_date_str else today - timedelta(days=7)
    
    alert_users = []
    
    users = User.query.filter_by(is_active=True).all()
    
    for user in users:
        if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
            if user.department_id != current_user.department_id:
                continue
        
        absent_count = AttendanceRecord.query.filter(
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.date >= start_date,
            AttendanceRecord.date <= today,
            AttendanceRecord.is_absent == True
        ).count()
        
        if absent_count >= threshold_days:
            alert_users.append({
                'user': user,
                'absent_count': absent_count
            })
    
    departments = Department.query.all()
    
    return render_template('notification/absenteeism_alerts.html',
                          alert_users=alert_users,
                          threshold_days=threshold_days,
                          start_date=start_date,
                          departments=departments)

@notification.route('/tasks/pending')
@login_required
def pending_tasks():
    pending_count = 0
    tasks = []
    
    if current_user.is_manager or current_user.is_hr or current_user.is_admin:
        if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
            if current_user.department_id:
                dept_users = User.query.filter_by(
                    department_id=current_user.department_id,
                    is_active=True
                ).all()
                user_ids = [u.id for u in dept_users]
            else:
                user_ids = []
        else:
            user_ids = None
        
        if user_ids is None or user_ids:
            pending_leaves = LeaveRequest.query.filter(
                LeaveRequest.status == 'pending',
                (user_ids is None) | (LeaveRequest.user_id.in_(user_ids))
            ).all()
            
            for leave in pending_leaves:
                tasks.append({
                    'type': 'leave',
                    'id': leave.id,
                    'title': f'请假申请待审批 - {leave.user.name}',
                    'description': f'{leave.leave_type.name}，{leave.start_date} 至 {leave.end_date}',
                    'url': url_for('leave.request_detail', request_id=leave.id),
                    'created_at': leave.created_at
                })
                pending_count += 1
            
            pending_overtimes = OvertimeRequest.query.filter(
                OvertimeRequest.status == 'pending',
                (user_ids is None) | (OvertimeRequest.user_id.in_(user_ids))
            ).all()
            
            for ot in pending_overtimes:
                tasks.append({
                    'type': 'overtime',
                    'id': ot.id,
                    'title': f'加班申请待审批 - {ot.user.name}',
                    'description': f'{ot.date}，{ot.total_hours}小时',
                    'url': url_for('overtime.request_detail', request_id=ot.id),
                    'created_at': ot.created_at
                })
                pending_count += 1
        
        if current_user.is_hr or current_user.is_admin:
            pending_exceptions = ExceptionAttendance.query.filter_by(
                status='pending'
            ).all()
            
            for exc in pending_exceptions:
                tasks.append({
                    'type': 'exception',
                    'id': exc.id,
                    'title': f'异常考勤待审核 - {exc.user.name}',
                    'description': f'{exc.date}，{exc.exception_type}',
                    'url': url_for('exception_attendance.request_detail', request_id=exc.id),
                    'created_at': exc.created_at
                })
                pending_count += 1
    
    if request.is_json:
        return jsonify({
            'pending_count': pending_count,
            'tasks': [{
                'type': t['type'],
                'id': t['id'],
                'title': t['title'],
                'description': t['description'],
                'url': t['url'],
                'created_at': t['created_at'].isoformat()
            } for t in tasks]
        })
    
    return render_template('notification/pending_tasks.html',
                          tasks=tasks,
                          pending_count=pending_count)

@notification.route('/send-email/<int:notification_id>', methods=['POST'])
@login_required
@role_required('admin')
def send_email_notification(notification_id):
    notif = Notification.query.get_or_404(notification_id)
    
    if notif.email_sent:
        return jsonify({'error': '邮件已发送'}), 400
    
    user = User.query.get(notif.user_id)
    if not user or not user.email:
        return jsonify({'error': '用户邮箱不存在'}), 400
    
    try:
        msg = Message(
            subject=notif.title,
            recipients=[user.email],
            body=notif.message
        )
        mail.send(msg)
        
        notif.email_sent = True
        notif.email_sent_at = datetime.utcnow()
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': '邮件发送成功',
            'email_sent_at': notif.email_sent_at.isoformat()
        })
    except Exception as e:
        return jsonify({'error': f'邮件发送失败: {str(e)}'}), 500

@notification.route('/check-expired-leaves', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def check_expired_leaves():
    today = date.today()
    
    pending_leaves = LeaveRequest.query.filter(
        LeaveRequest.status == 'pending',
        LeaveRequest.end_date < today,
        LeaveRequest.is_expired == False,
        LeaveRequest.expiration_reminder_sent == False
    ).all()
    
    expired_count = 0
    for leave in pending_leaves:
        leave.is_expired = True
        
        notification = Notification(
            user_id=leave.user_id,
            notification_type='leave_expired',
            title='请假申请已过期',
            message=f'您的请假申请（{leave.start_date.strftime("%Y-%m-%d")} 至 {leave.end_date.strftime("%Y-%m-%d")}）已过期未审批，请联系HR处理。',
            reference_id=leave.id,
            reference_type='leave'
        )
        db.session.add(notification)
        
        if leave.user.department and leave.user.department.manager:
            manager_notification = Notification(
                user_id=leave.user.department.manager.id,
                notification_type='leave_expired',
                title='员工请假申请过期提醒',
                message=f'员工 {leave.user.name} 的请假申请已过期未审批，请及时处理。',
                reference_id=leave.id,
                reference_type='leave'
            )
            db.session.add(manager_notification)
        
        expired_count += 1
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'expired_count': expired_count,
        'message': f'已处理 {expired_count} 个过期请假申请'
    })

@notification.route('/overtime-reminders', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def overtime_reminders():
    today = date.today()
    reminder_threshold_days = 3
    
    pending_overtimes = OvertimeRequest.query.filter(
        OvertimeRequest.status == 'pending',
        OvertimeRequest.created_at <= today - timedelta(days=reminder_threshold_days),
        OvertimeRequest.reminder_sent == False
    ).all()
    
    reminder_count = 0
    for ot in pending_overtimes:
        if ot.user.department and ot.user.department.manager:
            notification = Notification(
                user_id=ot.user.department.manager.id,
                notification_type='overtime_pending',
                title='加班申请待审批提醒',
                message=f'员工 {ot.user.name} 的加班申请（{ot.date.strftime("%Y-%m-%d")}）已等待 {reminder_threshold_days} 天未处理，请及时审批。',
                reference_id=ot.id,
                reference_type='overtime'
            )
            db.session.add(notification)
        
        ot.reminder_sent = True
        reminder_count += 1
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'reminder_count': reminder_count,
        'message': f'已发送 {reminder_count} 条加班审批提醒'
    })
