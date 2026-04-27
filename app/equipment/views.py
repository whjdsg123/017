from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, time, timedelta
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
import uuid
import secrets
from app import db
from app.equipment import equipment
from app.auth.views import role_required
from app.models import (
    User, Department, EquipmentType, Equipment,
    EquipmentReservation, Notification
)

def generate_authorization_code():
    return secrets.token_urlsafe(16)

@equipment.route('/types')
@login_required
@role_required('admin', 'hr')
def list_types():
    types = EquipmentType.query.filter_by(is_active=True).all()
    
    if request.is_json:
        return jsonify({
            'types': [{
                'id': t.id,
                'name': t.name,
                'code': t.code,
                'description': t.description,
                'min_job_level': t.min_job_level
            } for t in types]
        })
    
    return render_template('equipment/types.html', types=types)

@equipment.route('/types/create', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def create_type():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        existing = EquipmentType.query.filter(
            or_(
                EquipmentType.name == data['name'],
                EquipmentType.code == data['code']
            )
        ).first()
        
        if existing:
            if request.is_json:
                return jsonify({'error': '设备类型名称或代码已存在'}), 400
            flash('设备类型名称或代码已存在', 'danger')
            return redirect(url_for('equipment.create_type'))
        
        eq_type = EquipmentType(
            name=data['name'],
            code=data['code'],
            description=data.get('description'),
            min_job_level=int(data.get('min_job_level', 1))
        )
        
        db.session.add(eq_type)
        db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '设备类型创建成功',
                'type_id': eq_type.id
            }), 201
        
        flash('设备类型创建成功', 'success')
        return redirect(url_for('equipment.list_types'))
    
    return render_template('equipment/type_form.html', eq_type=None)

@equipment.route('/types/<int:type_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def edit_type(type_id):
    eq_type = EquipmentType.query.get_or_404(type_id)
    
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        existing = EquipmentType.query.filter(
            or_(
                EquipmentType.name == data['name'],
                EquipmentType.code == data['code']
            ),
            EquipmentType.id != type_id
        ).first()
        
        if existing:
            if request.is_json:
                return jsonify({'error': '设备类型名称或代码已存在'}), 400
            flash('设备类型名称或代码已存在', 'danger')
            return redirect(url_for('equipment.edit_type', type_id=type_id))
        
        eq_type.name = data['name']
        eq_type.code = data['code']
        eq_type.description = data.get('description')
        eq_type.min_job_level = int(data.get('min_job_level', 1))
        
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '设备类型已更新'})
        
        flash('设备类型已更新', 'success')
        return redirect(url_for('equipment.list_types'))
    
    return render_template('equipment/type_form.html', eq_type=eq_type)

@equipment.route('/')
@login_required
def list_equipment():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    equipment_type_id = request.args.get('equipment_type_id', type=int)
    status = request.args.get('status')
    
    query = Equipment.query.filter_by(is_active=True)
    
    if equipment_type_id:
        query = query.filter_by(equipment_type_id=equipment_type_id)
    
    if status:
        query = query.filter_by(status=status)
    
    pagination = query.order_by(Equipment.name).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    equipments = pagination.items
    equipment_types = EquipmentType.query.filter_by(is_active=True).all()
    
    if request.is_json:
        return jsonify({
            'equipments': [{
                'id': e.id,
                'name': e.name,
                'equipment_type': e.equipment_type.name,
                'equipment_type_code': e.equipment_type.code,
                'min_job_level': e.equipment_type.min_job_level,
                'code': e.code,
                'location': e.location,
                'description': e.description,
                'status': e.status,
                'qr_code_url': e.qr_code_url
            } for e in equipments],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('equipment/list.html',
                          equipments=equipments,
                          pagination=pagination,
                          equipment_types=equipment_types,
                          equipment_type_id=equipment_type_id,
                          status=status)

@equipment.route('/available')
@login_required
def available_equipment():
    equipment_type_id = request.args.get('equipment_type_id', type=int)
    date_str = request.args.get('date')
    
    check_date = datetime.strptime(date_str, '%Y-%m-%d').date() if date_str else date.today()
    
    query = Equipment.query.filter_by(is_active=True, status='available')
    
    if equipment_type_id:
        query = query.filter_by(equipment_type_id=equipment_type_id)
    
    equipments = query.order_by(Equipment.name).all()
    
    available_equipments = []
    for eq in equipments:
        min_level = eq.equipment_type.min_job_level
        if current_user.job_level < min_level:
            continue
        
        overlapping_reservations = EquipmentReservation.query.filter(
            EquipmentReservation.equipment_id == eq.id,
            EquipmentReservation.reservation_date == check_date,
            EquipmentReservation.status.in_(['reserved', 'in_use'])
        ).all()
        
        occupied_slots = []
        for res in overlapping_reservations:
            occupied_slots.append({
                'start_time': str(res.start_time),
                'end_time': str(res.end_time)
            })
        
        available_equipments.append({
            'id': eq.id,
            'name': eq.name,
            'equipment_type': eq.equipment_type.name,
            'equipment_type_code': eq.equipment_type.code,
            'min_job_level': min_level,
            'code': eq.code,
            'location': eq.location,
            'occupied_slots': occupied_slots
        })
    
    equipment_types = EquipmentType.query.filter_by(is_active=True).all()
    
    if request.is_json:
        return jsonify({
            'date': check_date.isoformat(),
            'user_job_level': current_user.job_level,
            'available_equipments': available_equipments,
            'equipment_types': [{
                'id': t.id,
                'name': t.name,
                'min_job_level': t.min_job_level
            } for t in equipment_types if t.min_job_level <= current_user.job_level]
        })
    
    return render_template('equipment/available.html',
                          available_equipments=available_equipments,
                          equipment_types=equipment_types,
                          check_date=check_date)

@equipment.route('/create', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def create_equipment():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        if data.get('code'):
            existing = Equipment.query.filter_by(code=data['code']).first()
            if existing:
                if request.is_json:
                    return jsonify({'error': '设备编号已存在'}), 400
                flash('设备编号已存在', 'danger')
                return redirect(url_for('equipment.create_equipment'))
        
        eq = Equipment(
            name=data['name'],
            equipment_type_id=int(data['equipment_type_id']),
            code=data.get('code') or f'EQ-{datetime.now().strftime("%Y%m%d%H%M%S")}',
            location=data.get('location'),
            description=data.get('description'),
            status='available'
        )
        
        db.session.add(eq)
        db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '设备创建成功',
                'equipment_id': eq.id
            }), 201
        
        flash('设备创建成功', 'success')
        return redirect(url_for('equipment.list_equipment'))
    
    equipment_types = EquipmentType.query.filter_by(is_active=True).all()
    return render_template('equipment/equipment_form.html', 
                          equipment=None, 
                          equipment_types=equipment_types)

@equipment.route('/<int:equipment_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def edit_equipment(equipment_id):
    eq = Equipment.query.get_or_404(equipment_id)
    
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        if data.get('code'):
            existing = Equipment.query.filter(
                Equipment.code == data['code'],
                Equipment.id != equipment_id
            ).first()
            if existing:
                if request.is_json:
                    return jsonify({'error': '设备编号已存在'}), 400
                flash('设备编号已存在', 'danger')
                return redirect(url_for('equipment.edit_equipment', equipment_id=equipment_id))
        
        eq.name = data['name']
        eq.equipment_type_id = int(data['equipment_type_id'])
        eq.code = data.get('code') or eq.code
        eq.location = data.get('location')
        eq.description = data.get('description')
        eq.status = data.get('status', eq.status)
        
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '设备已更新'})
        
        flash('设备已更新', 'success')
        return redirect(url_for('equipment.list_equipment'))
    
    equipment_types = EquipmentType.query.filter_by(is_active=True).all()
    return render_template('equipment/equipment_form.html', 
                          equipment=eq, 
                          equipment_types=equipment_types)

@equipment.route('/<int:equipment_id>')
@login_required
def equipment_detail(equipment_id):
    eq = Equipment.query.get_or_404(equipment_id)
    
    min_level = eq.equipment_type.min_job_level
    can_reserve = current_user.job_level >= min_level
    
    upcoming_reservations = EquipmentReservation.query.filter(
        EquipmentReservation.equipment_id == equipment_id,
        EquipmentReservation.reservation_date >= date.today(),
        EquipmentReservation.status.in_(['reserved', 'in_use'])
    ).order_by(EquipmentReservation.reservation_date, EquipmentReservation.start_time).all()
    
    recent_reservations = EquipmentReservation.query.filter_by(
        equipment_id=equipment_id
    ).order_by(EquipmentReservation.created_at.desc()).limit(10).all()
    
    if request.is_json:
        return jsonify({
            'id': eq.id,
            'name': eq.name,
            'equipment_type': eq.equipment_type.name,
            'equipment_type_code': eq.equipment_type.code,
            'min_job_level': min_level,
            'can_reserve': can_reserve,
            'code': eq.code,
            'location': eq.location,
            'description': eq.description,
            'status': eq.status,
            'qr_code_url': eq.qr_code_url,
            'upcoming_reservations': [{
                'id': r.id,
                'user_name': r.user.name,
                'reservation_date': r.reservation_date.isoformat(),
                'start_time': str(r.start_time),
                'end_time': str(r.end_time),
                'status': r.status,
                'purpose': r.purpose
            } for r in upcoming_reservations]
        })
    
    return render_template('equipment/detail.html',
                          equipment=eq,
                          can_reserve=can_reserve,
                          upcoming_reservations=upcoming_reservations,
                          recent_reservations=recent_reservations)

@equipment.route('/reserve', methods=['GET', 'POST'])
@login_required
def reserve_equipment():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        equipment_id = data.get('equipment_id', type=int)
        eq = Equipment.query.get(equipment_id)
        
        if not eq:
            if request.is_json:
                return jsonify({'error': '设备不存在'}), 404
            flash('设备不存在', 'danger')
            return redirect(url_for('equipment.available_equipment'))
        
        min_level = eq.equipment_type.min_job_level
        if current_user.job_level < min_level:
            if request.is_json:
                return jsonify({'error': f'您的职级（{current_user.job_level}级）低于最低预约级别（{min_level}级）'}), 403
            flash(f'您的职级（{current_user.job_level}级）低于最低预约级别（{min_level}级）', 'danger')
            return redirect(url_for('equipment.available_equipment'))
        
        try:
            reservation_date = datetime.strptime(data['reservation_date'], '%Y-%m-%d').date()
        except (KeyError, ValueError):
            if request.is_json:
                return jsonify({'error': '请提供有效的预约日期'}), 400
            flash('请提供有效的预约日期', 'danger')
            return redirect(url_for('equipment.reserve_equipment'))
        
        if reservation_date < date.today():
            if request.is_json:
                return jsonify({'error': '不能预约过去的日期'}), 400
            flash('不能预约过去的日期', 'danger')
            return redirect(url_for('equipment.reserve_equipment'))
        
        try:
            start_time = datetime.strptime(data['start_time'], '%H:%M').time()
            end_time = datetime.strptime(data['end_time'], '%H:%M').time()
        except (KeyError, ValueError):
            if request.is_json:
                return jsonify({'error': '请提供有效的时间'}), 400
            flash('请提供有效的时间', 'danger')
            return redirect(url_for('equipment.reserve_equipment'))
        
        if start_time >= end_time:
            if request.is_json:
                return jsonify({'error': '结束时间必须晚于开始时间'}), 400
            flash('结束时间必须晚于开始时间', 'danger')
            return redirect(url_for('equipment.reserve_equipment'))
        
        overlapping = EquipmentReservation.query.filter(
            EquipmentReservation.equipment_id == equipment_id,
            EquipmentReservation.reservation_date == reservation_date,
            EquipmentReservation.status.in_(['reserved', 'in_use']),
            EquipmentReservation.start_time < end_time,
            EquipmentReservation.end_time > start_time
        ).first()
        
        if overlapping:
            if request.is_json:
                return jsonify({
                    'error': '该时间段已被预约',
                    'conflicting_reservation': {
                        'user_name': overlapping.user.name,
                        'start_time': str(overlapping.start_time),
                        'end_time': str(overlapping.end_time)
                    }
                }), 400
            flash('该时间段已被预约', 'danger')
            return redirect(url_for('equipment.reserve_equipment', equipment_id=equipment_id))
        
        reservation = EquipmentReservation(
            user_id=current_user.id,
            equipment_id=equipment_id,
            reservation_date=reservation_date,
            start_time=start_time,
            end_time=end_time,
            purpose=data.get('purpose'),
            status='reserved'
        )
        
        db.session.add(reservation)
        db.session.commit()
        
        notification = Notification(
            user_id=current_user.id,
            notification_type='reservation_confirmed',
            title='设备预约成功',
            message=f'您已成功预约 {eq.name}，时间：{reservation_date.strftime("%Y-%m-%d")} {start_time.strftime("%H:%M")}-{end_time.strftime("%H:%M")}。',
            reference_id=reservation.id,
            reference_type='reservation'
        )
        db.session.add(notification)
        db.session.commit()
        
        if request.is_json:
            return jsonify({
                'success': True,
                'message': '设备预约成功',
                'reservation_id': reservation.id,
                'authorization_code_url': url_for('equipment.get_authorization_code', reservation_id=reservation.id, _external=True)
            }), 201
        
        flash('设备预约成功', 'success')
        return redirect(url_for('equipment.my_reservations'))
    
    equipment_id = request.args.get('equipment_id', type=int)
    equipment_types = EquipmentType.query.filter_by(is_active=True).all()
    
    available_types = [t for t in equipment_types if t.min_job_level <= current_user.job_level]
    
    return render_template('equipment/reserve_form.html',
                          equipment_types=available_types,
                          equipment_id=equipment_id)

@equipment.route('/my-reservations')
@login_required
def my_reservations():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    status = request.args.get('status')
    
    query = EquipmentReservation.query.filter_by(user_id=current_user.id)
    
    if status:
        query = query.filter_by(status=status)
    
    pagination = query.order_by(EquipmentReservation.reservation_date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    reservations = pagination.items
    
    if request.is_json:
        return jsonify({
            'reservations': [{
                'id': r.id,
                'equipment_name': r.equipment.name,
                'equipment_type': r.equipment.equipment_type.name,
                'reservation_date': r.reservation_date.isoformat(),
                'start_time': str(r.start_time),
                'end_time': str(r.end_time),
                'purpose': r.purpose,
                'status': r.status,
                'is_authorized': r.is_authorized,
                'authorization_code': r.authorization_code,
                'actual_start_time': r.actual_start_time.isoformat() if r.actual_start_time else None,
                'actual_end_time': r.actual_end_time.isoformat() if r.actual_end_time else None,
                'created_at': r.created_at.isoformat()
            } for r in reservations],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('equipment/my_reservations.html',
                          reservations=reservations,
                          pagination=pagination,
                          status=status)

@equipment.route('/reservation/<int:reservation_id>')
@login_required
def reservation_detail(reservation_id):
    reservation = EquipmentReservation.query.get_or_404(reservation_id)
    
    if reservation.user_id != current_user.id and not current_user.is_admin and not current_user.is_hr:
        if request.is_json:
            return jsonify({'error': '无权访问此预约'}), 403
        flash('无权访问此预约', 'danger')
        return redirect(url_for('equipment.my_reservations'))
    
    if request.is_json:
        return jsonify({
            'id': reservation.id,
            'user_name': reservation.user.name,
            'employee_id': reservation.user.employee_id,
            'equipment_name': reservation.equipment.name,
            'equipment_type': reservation.equipment.equipment_type.name,
            'equipment_code': reservation.equipment.code,
            'location': reservation.equipment.location,
            'reservation_date': reservation.reservation_date.isoformat(),
            'start_time': str(reservation.start_time),
            'end_time': str(reservation.end_time),
            'purpose': reservation.purpose,
            'status': reservation.status,
            'is_authorized': reservation.is_authorized,
            'authorized_at': reservation.authorized_at.isoformat() if reservation.authorized_at else None,
            'authorized_by': reservation.authorized_by.name if reservation.authorized_by else None,
            'actual_start_time': reservation.actual_start_time.isoformat() if reservation.actual_start_time else None,
            'actual_end_time': reservation.actual_end_time.isoformat() if reservation.actual_end_time else None,
            'created_at': reservation.created_at.isoformat()
        })
    
    return render_template('equipment/reservation_detail.html', reservation=reservation)

@equipment.route('/reservation/<int:reservation_id>/cancel', methods=['POST'])
@login_required
def cancel_reservation(reservation_id):
    reservation = EquipmentReservation.query.get_or_404(reservation_id)
    
    if reservation.user_id != current_user.id and not current_user.is_admin:
        if request.is_json:
            return jsonify({'error': '只能取消自己的预约'}), 403
        flash('只能取消自己的预约', 'danger')
        return redirect(url_for('equipment.my_reservations'))
    
    if reservation.status not in ['reserved']:
        if request.is_json:
            return jsonify({'error': '该预约无法取消'}), 400
        flash('该预约无法取消', 'danger')
        return redirect(url_for('equipment.my_reservations'))
    
    if reservation.reservation_date < date.today():
        if request.is_json:
            return jsonify({'error': '预约时间已过，无法取消'}), 400
        flash('预约时间已过，无法取消', 'danger')
        return redirect(url_for('equipment.my_reservations'))
    
    reservation.status = 'cancelled'
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '预约已取消'})
    
    flash('预约已取消', 'info')
    return redirect(url_for('equipment.my_reservations'))

@equipment.route('/reservation/<int:reservation_id>/authorize', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def authorize_reservation(reservation_id):
    reservation = EquipmentReservation.query.get_or_404(reservation_id)
    
    if reservation.status != 'reserved':
        if request.is_json:
            return jsonify({'error': '该预约无法授权'}), 400
        flash('该预约无法授权', 'danger')
        return redirect(url_for('equipment.reservation_detail', reservation_id=reservation_id))
    
    authorization_code = generate_authorization_code()
    
    reservation.authorization_code = authorization_code
    reservation.is_authorized = True
    reservation.authorized_at = datetime.utcnow()
    reservation.authorized_by_id = current_user.id
    
    db.session.commit()
    
    notification = Notification(
        user_id=reservation.user_id,
        notification_type='reservation_authorized',
        title='设备预约已授权',
        message=f'您预约的 {reservation.equipment.name} 已被授权。授权码：{authorization_code}',
        reference_id=reservation.id,
        reference_type='reservation'
    )
    db.session.add(notification)
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '预约已授权',
            'authorization_code': authorization_code
        })
    
    flash(f'预约已授权，授权码：{authorization_code}', 'success')
    return redirect(url_for('equipment.reservation_detail', reservation_id=reservation_id))

@equipment.route('/reservation/<int:reservation_id>/auth-code')
@login_required
def get_authorization_code(reservation_id):
    reservation = EquipmentReservation.query.get_or_404(reservation_id)
    
    if reservation.user_id != current_user.id and not current_user.is_admin and not current_user.is_hr:
        return jsonify({'error': '无权访问此授权码'}), 403
    
    if not reservation.is_authorized:
        return jsonify({'error': '预约尚未授权'}), 400
    
    return jsonify({
        'reservation_id': reservation.id,
        'equipment_name': reservation.equipment.name,
        'authorization_code': reservation.authorization_code,
        'valid_from': reservation.reservation_date.isoformat(),
        'start_time': str(reservation.start_time),
        'end_time': str(reservation.end_time),
        'qr_code_data': f'auth:{reservation.authorization_code}:{reservation.id}'
    })

@equipment.route('/scan-authorize', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def scan_authorize():
    data = request.form if request.form else request.json
    qr_data = data.get('qr_data')
    equipment_id = data.get('equipment_id', type=int)
    
    if not qr_data or not qr_data.startswith('auth:'):
        return jsonify({'error': '无效的授权二维码'}), 400
    
    parts = qr_data.split(':')
    if len(parts) < 3:
        return jsonify({'error': '无效的授权码格式'}), 400
    
    authorization_code = parts[1]
    reservation_id = int(parts[2])
    
    reservation = EquipmentReservation.query.filter_by(
        id=reservation_id,
        authorization_code=authorization_code,
        is_authorized=True
    ).first()
    
    if not reservation:
        return jsonify({'error': '授权码无效或已过期'}), 404
    
    if equipment_id and reservation.equipment_id != equipment_id:
        return jsonify({'error': '授权码与当前设备不匹配'}), 400
    
    today = date.today()
    now = datetime.now().time()
    
    if reservation.reservation_date != today:
        return jsonify({'error': f'预约日期为 {reservation.reservation_date}，今天无法使用'}), 400
    
    if now < reservation.start_time:
        return jsonify({'error': f'预约时间未到，最早可在 {reservation.start_time} 开始使用'}), 400
    
    if now > reservation.end_time:
        return jsonify({'error': '预约时间已过'}), 400
    
    reservation.status = 'in_use'
    reservation.actual_start_time = datetime.now()
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': '设备使用已确认',
        'reservation_id': reservation.id,
        'user_name': reservation.user.name,
        'equipment_name': reservation.equipment.name,
        'start_time': str(reservation.start_time),
        'end_time': str(reservation.end_time),
        'actual_start_time': reservation.actual_start_time.isoformat()
    })

@equipment.route('/reservation/<int:reservation_id>/complete', methods=['POST'])
@login_required
def complete_reservation(reservation_id):
    reservation = EquipmentReservation.query.get_or_404(reservation_id)
    
    if reservation.user_id != current_user.id and not current_user.is_admin and not current_user.is_hr:
        if request.is_json:
            return jsonify({'error': '无权完成此预约'}), 403
        flash('无权完成此预约', 'danger')
        return redirect(url_for('equipment.my_reservations'))
    
    if reservation.status != 'in_use':
        if request.is_json:
            return jsonify({'error': '该预约未在使用中'}), 400
        flash('该预约未在使用中', 'danger')
        return redirect(url_for('equipment.reservation_detail', reservation_id=reservation_id))
    
    reservation.status = 'completed'
    reservation.actual_end_time = datetime.now()
    
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '设备使用已完成',
            'actual_duration': (reservation.actual_end_time - reservation.actual_start_time).total_seconds() / 3600
        })
    
    flash('设备使用已完成', 'success')
    return redirect(url_for('equipment.my_reservations'))

@equipment.route('/admin/reservations')
@login_required
@role_required('admin', 'hr')
def admin_reservations():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    user_id = request.args.get('user_id', type=int)
    equipment_id = request.args.get('equipment_id', type=int)
    status = request.args.get('status')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = EquipmentReservation.query
    
    if user_id:
        query = query.filter_by(user_id=user_id)
    
    if equipment_id:
        query = query.filter_by(equipment_id=equipment_id)
    
    if status:
        query = query.filter_by(status=status)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d').date()
            query = query.filter(EquipmentReservation.reservation_date >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d').date()
            query = query.filter(EquipmentReservation.reservation_date <= end)
        except ValueError:
            pass
    
    pagination = query.order_by(EquipmentReservation.reservation_date.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    reservations = pagination.items
    equipments = Equipment.query.filter_by(is_active=True).all()
    
    if request.is_json:
        return jsonify({
            'reservations': [{
                'id': r.id,
                'user_name': r.user.name,
                'employee_id': r.user.employee_id,
                'equipment_name': r.equipment.name,
                'equipment_type': r.equipment.equipment_type.name,
                'reservation_date': r.reservation_date.isoformat(),
                'start_time': str(r.start_time),
                'end_time': str(r.end_time),
                'status': r.status,
                'is_authorized': r.is_authorized,
                'created_at': r.created_at.isoformat()
            } for r in reservations],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('equipment/admin_reservations.html',
                          reservations=reservations,
                          pagination=pagination,
                          equipments=equipments,
                          user_id=user_id,
                          equipment_id=equipment_id,
                          status=status,
                          start_date=start_date,
                          end_date=end_date)

from app.services.attendance_machine import AttendanceMachineService, AttendanceMachineAPISimulator

@equipment.route('/machine/punch', methods=['POST'])
def machine_punch():
    data = request.json
    
    if not data:
        return jsonify({
            'success': False,
            'error': '无效的请求数据',
            'error_code': 'INVALID_REQUEST'
        }), 400
    
    machine_code = data.get('machine_code')
    employee_id = data.get('employee_id') or data.get('card_number')
    punch_time_str = data.get('punch_time')
    punch_type = data.get('punch_type', 'auto')
    verify_method = data.get('verify_method', 'card')
    
    if not machine_code:
        return jsonify({
            'success': False,
            'error': '缺少考勤机编号',
            'error_code': 'MISSING_MACHINE_CODE'
        }), 400
    
    if not employee_id:
        return jsonify({
            'success': False,
            'error': '缺少员工编号/卡号',
            'error_code': 'MISSING_EMPLOYEE_ID'
        }), 400
    
    punch_time = None
    if punch_time_str:
        try:
            if isinstance(punch_time_str, str):
                if 'T' in punch_time_str:
                    punch_time = datetime.fromisoformat(punch_time_str)
                else:
                    punch_time = datetime.strptime(punch_time_str, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            pass
    
    result = AttendanceMachineService.record_punch(
        machine_code=machine_code,
        employee_id=employee_id,
        punch_time=punch_time,
        punch_type=punch_type,
        verify_method=verify_method
    )
    
    if result.get('success'):
        return jsonify(result), 200
    else:
        return jsonify(result), 400

@equipment.route('/machine/batch-punch', methods=['POST'])
def machine_batch_punch():
    data = request.json
    
    if not data or 'punches' not in data:
        return jsonify({
            'success': False,
            'error': '缺少打卡数据',
            'error_code': 'MISSING_PUNCH_DATA'
        }), 400
    
    result = AttendanceMachineService.batch_upload_punches(data['punches'])
    
    return jsonify(result), 200

@equipment.route('/machine/status/<machine_code>')
def machine_status(machine_code):
    result = AttendanceMachineService.get_machine_status(machine_code)
    
    if result.get('success'):
        return jsonify(result), 200
    else:
        return jsonify(result), 400

@equipment.route('/machine/sync/<machine_code>', methods=['POST'])
def machine_sync(machine_code):
    data = request.json or {}
    sync_type = data.get('sync_type', 'all')
    
    result = AttendanceMachineService.sync_machine_data(
        machine_code=machine_code,
        sync_type=sync_type
    )
    
    return jsonify(result), 200

@equipment.route('/machine/simulate/punch', methods=['POST'])
def simulate_machine_punch():
    data = request.json
    
    if not data:
        return jsonify({
            'success': False,
            'error': '无效的请求数据'
        }), 400
    
    machine_code = data.get('machine_code', 'ATT-001')
    card_number = data.get('card_number')
    punch_type = data.get('punch_type', 'auto')
    verify_method = data.get('verify_method', 'card')
    
    if not card_number:
        return jsonify({
            'success': False,
            'error': '缺少卡号'
        }), 400
    
    if verify_method == 'card':
        punch_data = AttendanceMachineAPISimulator.simulate_punch_request(
            machine_code=machine_code,
            card_number=card_number,
            punch_type=punch_type
        )
    elif verify_method == 'fingerprint':
        punch_data = AttendanceMachineAPISimulator.simulate_fingerprint_punch(
            machine_code=machine_code,
            fingerprint_id=card_number,
            punch_type=punch_type
        )
    elif verify_method == 'face':
        punch_data = AttendanceMachineAPISimulator.simulate_face_punch(
            machine_code=machine_code,
            face_id=card_number,
            punch_type=punch_type
        )
    else:
        punch_data = AttendanceMachineAPISimulator.simulate_punch_request(
            machine_code=machine_code,
            card_number=card_number,
            punch_type=punch_type
        )
    
    result = AttendanceMachineService.record_punch(
        machine_code=punch_data['machine_code'],
        employee_id=punch_data.get('card_number') or punch_data.get('fingerprint_id') or punch_data.get('face_id'),
        punch_time=datetime.fromisoformat(punch_data['punch_time']),
        punch_type=punch_data['punch_type'],
        verify_method=punch_data['verify_method']
    )
    
    return jsonify({
        'simulated_data': punch_data,
        'result': result
    }), 200

@equipment.route('/machine/attendance-machines')
@login_required
def list_attendance_machines():
    from app.models import EquipmentType
    
    attendance_type = EquipmentType.query.filter_by(code='attendance_machine').first()
    
    if not attendance_type:
        return jsonify({
            'success': False,
            'error': '考勤机类型未找到'
        }), 404
    
    machines = Equipment.query.filter_by(
        equipment_type_id=attendance_type.id,
        is_active=True
    ).all()
    
    return jsonify({
        'success': True,
        'machines': [{
            'id': m.id,
            'name': m.name,
            'code': m.code,
            'location': m.location,
            'description': m.description,
            'status': m.status
        } for m in machines]
    })
