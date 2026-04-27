from flask import render_template, redirect, url_for, flash, request, jsonify
from flask_login import login_required, current_user
from datetime import datetime, date, timedelta
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_, or_
from app import db
from app.budget import budget
from app.auth.views import role_required
from app.models import (
    User, Department, AttendanceBudget, BudgetTransaction,
    AttendanceRecord, AttendanceStatistics, Notification
)

DEFAULT_FULL_ATTENDANCE_BONUS = 200
DEFAULT_LATE_PENALTY = 50
DEFAULT_ABSENT_PENALTY = 200

def get_or_create_budget(department_id, year, month):
    budget = AttendanceBudget.query.filter_by(
        department_id=department_id,
        year=year,
        month=month
    ).first()
    
    if not budget:
        dept = Department.query.get(department_id)
        if not dept:
            return None
        
        employee_count = dept.users.filter_by(is_active=True).count()
        total_budget = employee_count * DEFAULT_FULL_ATTENDANCE_BONUS * 1.5
        
        budget = AttendanceBudget(
            department_id=department_id,
            year=year,
            month=month,
            total_budget=total_budget,
            frozen_amount=0,
            used_amount=0,
            remaining_budget=total_budget,
            full_attendance_bonus_per_person=DEFAULT_FULL_ATTENDANCE_BONUS,
            late_penalty_amount=DEFAULT_LATE_PENALTY,
            absent_penalty_amount=DEFAULT_ABSENT_PENALTY
        )
        db.session.add(budget)
        db.session.commit()
    
    return budget

@budget.route('/')
@login_required
@role_required('admin', 'hr', 'manager')
def list_budgets():
    year = request.args.get('year', date.today().year, type=int)
    month = request.args.get('month', date.today().month, type=int)
    department_id = request.args.get('department_id', type=int)
    
    query = AttendanceBudget.query.filter_by(year=year, month=month)
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        if current_user.department_id:
            query = query.filter_by(department_id=current_user.department_id)
    
    if department_id:
        query = query.filter_by(department_id=department_id)
    
    budgets = query.order_by(AttendanceBudget.department_id).all()
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'year': year,
            'month': month,
            'budgets': [{
                'id': b.id,
                'department_id': b.department_id,
                'department_name': b.department.name,
                'total_budget': b.total_budget,
                'frozen_amount': b.frozen_amount,
                'used_amount': b.used_amount,
                'remaining_budget': b.remaining_budget,
                'full_attendance_bonus_per_person': b.full_attendance_bonus_per_person,
                'late_penalty_amount': b.late_penalty_amount,
                'absent_penalty_amount': b.absent_penalty_amount,
                'status': b.status
            } for b in budgets]
        })
    
    return render_template('budget/list.html',
                          budgets=budgets,
                          departments=departments,
                          year=year,
                          month=month,
                          department_id=department_id)

@budget.route('/<int:budget_id>')
@login_required
@role_required('admin', 'hr', 'manager')
def budget_detail(budget_id):
    budget_obj = AttendanceBudget.query.get_or_404(budget_id)
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        if budget_obj.department_id != current_user.department_id:
            if request.is_json:
                return jsonify({'error': '无权访问此部门预算'}), 403
            flash('无权访问此部门预算', 'danger')
            return redirect(url_for('budget.list_budgets'))
    
    transactions = BudgetTransaction.query.filter_by(
        budget_id=budget_id
    ).order_by(BudgetTransaction.created_at.desc()).all()
    
    dept_employees = budget_obj.department.users.filter_by(is_active=True).all()
    
    employee_stats = []
    for emp in dept_employees:
        stats = AttendanceStatistics.query.filter_by(
            user_id=emp.id,
            year=budget_obj.year,
            month=budget_obj.month
        ).first()
        
        if stats:
            employee_stats.append({
                'user': emp,
                'stats': stats,
                'full_attendance': stats.full_attendance
            })
    
    if request.is_json:
        return jsonify({
            'budget': {
                'id': budget_obj.id,
                'department_id': budget_obj.department_id,
                'department_name': budget_obj.department.name,
                'year': budget_obj.year,
                'month': budget_obj.month,
                'total_budget': budget_obj.total_budget,
                'frozen_amount': budget_obj.frozen_amount,
                'used_amount': budget_obj.used_amount,
                'remaining_budget': budget_obj.remaining_budget,
                'full_attendance_bonus_per_person': budget_obj.full_attendance_bonus_per_person,
                'late_penalty_amount': budget_obj.late_penalty_amount,
                'absent_penalty_amount': budget_obj.absent_penalty_amount,
                'status': budget_obj.status
            },
            'transactions': [{
                'id': t.id,
                'transaction_type': t.transaction_type,
                'amount': t.amount,
                'description': t.description,
                'user_name': t.user.name if t.user else None,
                'is_freeze': t.is_freeze,
                'is_release': t.is_release,
                'created_at': t.created_at.isoformat()
            } for t in transactions],
            'employee_stats': [{
                'user_id': es['user'].id,
                'user_name': es['user'].name,
                'employee_id': es['user'].employee_id,
                'late_count': es['stats'].late_count,
                'early_leave_count': es['stats'].early_leave_count,
                'absent_count': es['stats'].absent_count,
                'leave_days': es['stats'].leave_days,
                'overtime_hours': es['stats'].overtime_hours,
                'full_attendance': es['full_attendance'],
                'attendance_rate': es['stats'].attendance_rate
            } for es in employee_stats]
        })
    
    return render_template('budget/detail.html',
                          budget=budget_obj,
                          transactions=transactions,
                          employee_stats=employee_stats)

@budget.route('/initialize', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def initialize_budgets():
    data = request.form if request.form else request.json
    year = data.get('year', date.today().year, type=int)
    month = data.get('month', date.today().month, type=int)
    
    departments = Department.query.all()
    created_count = 0
    
    for dept in departments:
        existing = AttendanceBudget.query.filter_by(
            department_id=dept.id,
            year=year,
            month=month
        ).first()
        
        if not existing:
            employee_count = dept.users.filter_by(is_active=True).count()
            total_budget = employee_count * DEFAULT_FULL_ATTENDANCE_BONUS * 1.5
            
            budget_obj = AttendanceBudget(
                department_id=dept.id,
                year=year,
                month=month,
                total_budget=total_budget,
                frozen_amount=0,
                used_amount=0,
                remaining_budget=total_budget,
                full_attendance_bonus_per_person=DEFAULT_FULL_ATTENDANCE_BONUS,
                late_penalty_amount=DEFAULT_LATE_PENALTY,
                absent_penalty_amount=DEFAULT_ABSENT_PENALTY
            )
            db.session.add(budget_obj)
            created_count += 1
    
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': f'已创建 {created_count} 个部门预算',
            'created_count': created_count
        })
    
    flash(f'已创建 {created_count} 个部门预算', 'success')
    return redirect(url_for('budget.list_budgets', year=year, month=month))

@budget.route('/<int:budget_id>/freeze-full-attendance', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def freeze_full_attendance(budget_id):
    budget_obj = AttendanceBudget.query.get_or_404(budget_id)
    dept = budget_obj.department
    
    employees = dept.users.filter_by(is_active=True).all()
    freeze_amount = len(employees) * budget_obj.full_attendance_bonus_per_person
    
    if budget_obj.frozen_amount >= freeze_amount:
        if request.is_json:
            return jsonify({'error': '全勤奖额度已冻结'}), 400
        flash('全勤奖额度已冻结', 'warning')
        return redirect(url_for('budget.budget_detail', budget_id=budget_id))
    
    if budget_obj.remaining_budget < freeze_amount:
        if request.is_json:
            return jsonify({'error': '剩余预算不足以冻结全勤奖额度'}), 400
        flash('剩余预算不足以冻结全勤奖额度', 'danger')
        return redirect(url_for('budget.budget_detail', budget_id=budget_id))
    
    budget_obj.frozen_amount += freeze_amount
    budget_obj.remaining_budget -= freeze_amount
    
    transaction = BudgetTransaction(
        budget_id=budget_obj.id,
        transaction_type='freeze',
        amount=freeze_amount,
        description=f'冻结全勤奖额度：{len(employees)}人 × {budget_obj.full_attendance_bonus_per_person}元',
        is_freeze=True
    )
    db.session.add(transaction)
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '全勤奖额度已冻结',
            'frozen_amount': freeze_amount,
            'employee_count': len(employees)
        })
    
    flash(f'已冻结 {len(employees)} 人全勤奖额度，共计 {freeze_amount} 元', 'success')
    return redirect(url_for('budget.budget_detail', budget_id=budget_id))

@budget.route('/<int:budget_id>/calculate-full-attendance', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def calculate_full_attendance(budget_id):
    budget_obj = AttendanceBudget.query.get_or_404(budget_id)
    
    first_day = date(budget_obj.year, budget_obj.month, 1)
    if budget_obj.month == 12:
        last_day = date(budget_obj.year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(budget_obj.year, budget_obj.month + 1, 1) - timedelta(days=1)
    
    employees = budget_obj.department.users.filter_by(is_active=True).all()
    
    full_attendance_count = 0
    release_amount = 0
    approved_amount = 0
    transactions = []
    
    for emp in employees:
        stats = AttendanceStatistics.query.filter_by(
            user_id=emp.id,
            year=budget_obj.year,
            month=budget_obj.month
        ).first()
        
        if not stats:
            late_count = 0
            early_leave_count = 0
            absent_count = 0
            records_query = db.session.query(
                func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
                func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
                func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count')
            ).filter(
                AttendanceRecord.user_id == emp.id,
                AttendanceRecord.date >= first_day,
                AttendanceRecord.date <= last_day
            ).first()
            
            if records_query:
                late_count = records_query.late_count or 0
                early_leave_count = records_query.early_leave_count or 0
                absent_count = records_query.absent_count or 0
            
            is_full_attendance = (late_count == 0 and early_leave_count == 0 and absent_count == 0)
            
            stats = AttendanceStatistics(
                user_id=emp.id,
                year=budget_obj.year,
                month=budget_obj.month,
                late_count=late_count,
                early_leave_count=early_leave_count,
                absent_count=absent_count,
                full_attendance=is_full_attendance
            )
            db.session.add(stats)
        else:
            is_full_attendance = stats.full_attendance
        
        if is_full_attendance:
            full_attendance_count += 1
            approved_amount += budget_obj.full_attendance_bonus_per_person
        else:
            release_amount += budget_obj.full_attendance_bonus_per_person
    
    if approved_amount > budget_obj.frozen_amount:
        if request.is_json:
            return jsonify({'error': '冻结额度不足，请先检查冻结情况'}), 400
        flash('冻结额度不足，请先检查冻结情况', 'danger')
        return redirect(url_for('budget.budget_detail', budget_id=budget_id))
    
    if release_amount > 0:
        budget_obj.frozen_amount -= release_amount
        budget_obj.remaining_budget += release_amount
        
        transaction = BudgetTransaction(
            budget_id=budget_obj.id,
            transaction_type='release',
            amount=release_amount,
            description=f'释放非全勤员工冻结额度：{len(employees) - full_attendance_count}人 × {budget_obj.full_attendance_bonus_per_person}元',
            is_release=True
        )
        db.session.add(transaction)
        transactions.append(transaction)
    
    budget_obj.last_calculated_at = datetime.utcnow()
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '全勤奖计算完成',
            'total_employees': len(employees),
            'full_attendance_count': full_attendance_count,
            'non_full_attendance_count': len(employees) - full_attendance_count,
            'approved_amount': approved_amount,
            'released_amount': release_amount
        })
    
    flash(f'全勤奖计算完成：全勤 {full_attendance_count} 人，已释放 {len(employees) - full_attendance_count} 人额度', 'success')
    return redirect(url_for('budget.budget_detail', budget_id=budget_id))

@budget.route('/<int:budget_id>/grant-full-attendance', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def grant_full_attendance(budget_id):
    budget_obj = AttendanceBudget.query.get_or_404(budget_id)
    
    if not budget_obj.last_calculated_at:
        if request.is_json:
            return jsonify({'error': '请先进行全勤奖计算'}), 400
        flash('请先进行全勤奖计算', 'warning')
        return redirect(url_for('budget.budget_detail', budget_id=budget_id))
    
    first_day = date(budget_obj.year, budget_obj.month, 1)
    if budget_obj.month == 12:
        last_day = date(budget_obj.year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(budget_obj.year, budget_obj.month + 1, 1) - timedelta(days=1)
    
    employees = budget_obj.department.users.filter_by(is_active=True).all()
    
    granted_count = 0
    total_amount = 0
    transactions = []
    
    for emp in employees:
        stats = AttendanceStatistics.query.filter_by(
            user_id=emp.id,
            year=budget_obj.year,
            month=budget_obj.month
        ).first()
        
        if stats and stats.full_attendance:
            bonus_amount = budget_obj.full_attendance_bonus_per_person
            
            if budget_obj.frozen_amount < bonus_amount:
                if request.is_json:
                    return jsonify({
                        'error': f'预算超支，无法发放全勤奖。剩余冻结额度：{budget_obj.frozen_amount}元'
                    }), 400
                flash(f'预算超支，无法发放全勤奖。剩余冻结额度：{budget_obj.frozen_amount}元', 'danger')
                return redirect(url_for('budget.budget_detail', budget_id=budget_id))
            
            budget_obj.frozen_amount -= bonus_amount
            budget_obj.used_amount += bonus_amount
            
            transaction = BudgetTransaction(
                budget_id=budget_obj.id,
                user_id=emp.id,
                transaction_type='grant',
                amount=bonus_amount,
                description=f'发放全勤奖：{emp.name} - {bonus_amount}元',
                reference_id=stats.id,
                reference_type='full_attendance_bonus'
            )
            db.session.add(transaction)
            
            notification = Notification(
                user_id=emp.id,
                notification_type='bonus_granted',
                title='全勤奖已发放',
                message=f'恭喜！您已获得 {budget_obj.year}年{budget_obj.month}月 全勤奖 {bonus_amount} 元。',
                reference_id=budget_obj.id,
                reference_type='budget'
            )
            db.session.add(notification)
            
            granted_count += 1
            total_amount += bonus_amount
    
    budget_obj.calculate_remaining()
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '全勤奖发放完成',
            'granted_count': granted_count,
            'total_amount': total_amount,
            'remaining_frozen': budget_obj.frozen_amount,
            'remaining_budget': budget_obj.remaining_budget
        })
    
    flash(f'全勤奖发放完成：共发放 {granted_count} 人，共计 {total_amount} 元', 'success')
    return redirect(url_for('budget.budget_detail', budget_id=budget_id))

@budget.route('/<int:budget_id>/apply-penalties', methods=['POST'])
@login_required
@role_required('admin', 'hr')
def apply_penalties(budget_id):
    budget_obj = AttendanceBudget.query.get_or_404(budget_id)
    
    first_day = date(budget_obj.year, budget_obj.month, 1)
    if budget_obj.month == 12:
        last_day = date(budget_obj.year + 1, 1, 1) - timedelta(days=1)
    else:
        last_day = date(budget_obj.year, budget_obj.month + 1, 1) - timedelta(days=1)
    
    employees = budget_obj.department.users.filter_by(is_active=True).all()
    
    penalty_count = 0
    total_penalty = 0
    transactions = []
    
    for emp in employees:
        records_query = db.session.query(
            func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
            func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
            func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count')
        ).filter(
            AttendanceRecord.user_id == emp.id,
            AttendanceRecord.date >= first_day,
            AttendanceRecord.date <= last_day
        ).first()
        
        if not records_query:
            continue
        
        late_count = records_query.late_count or 0
        early_leave_count = records_query.early_leave_count or 0
        absent_count = records_query.absent_count or 0
        
        if late_count > 0:
            penalty_amount = late_count * budget_obj.late_penalty_amount
            total_penalty += penalty_amount
            penalty_count += late_count
            
            budget_obj.remaining_budget += penalty_amount
            
            transaction = BudgetTransaction(
                budget_id=budget_obj.id,
                user_id=emp.id,
                transaction_type='penalty_late',
                amount=penalty_amount,
                description=f'迟到罚款：{emp.name} - {late_count}次 × {budget_obj.late_penalty_amount}元 = {penalty_amount}元'
            )
            db.session.add(transaction)
        
        if absent_count > 0:
            penalty_amount = absent_count * budget_obj.absent_penalty_amount
            total_penalty += penalty_amount
            penalty_count += absent_count
            
            budget_obj.remaining_budget += penalty_amount
            
            transaction = BudgetTransaction(
                budget_id=budget_obj.id,
                user_id=emp.id,
                transaction_type='penalty_absent',
                amount=penalty_amount,
                description=f'旷工罚款：{emp.name} - {absent_count}次 × {budget_obj.absent_penalty_amount}元 = {penalty_amount}元'
            )
            db.session.add(transaction)
    
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True,
            'message': '考勤罚款已计算',
            'penalty_count': penalty_count,
            'total_penalty': total_penalty,
            'remaining_budget': budget_obj.remaining_budget
        })
    
    flash(f'考勤罚款计算完成：共 {penalty_count} 次违规，罚款合计 {total_penalty} 元', 'info')
    return redirect(url_for('budget.budget_detail', budget_id=budget_id))

@budget.route('/<int:budget_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def edit_budget(budget_id):
    budget_obj = AttendanceBudget.query.get_or_404(budget_id)
    
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        budget_obj.total_budget = float(data.get('total_budget', budget_obj.total_budget))
        budget_obj.full_attendance_bonus_per_person = float(
            data.get('full_attendance_bonus_per_person', budget_obj.full_attendance_bonus_per_person)
        )
        budget_obj.late_penalty_amount = float(
            data.get('late_penalty_amount', budget_obj.late_penalty_amount)
        )
        budget_obj.absent_penalty_amount = float(
            data.get('absent_penalty_amount', budget_obj.absent_penalty_amount)
        )
        budget_obj.status = data.get('status', budget_obj.status)
        
        budget_obj.calculate_remaining()
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '预算已更新'})
        
        flash('预算已更新', 'success')
        return redirect(url_for('budget.budget_detail', budget_id=budget_id))
    
    return render_template('budget/edit.html', budget=budget_obj)

@budget.route('/transactions')
@login_required
@role_required('admin', 'hr')
def list_transactions():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 50, type=int)
    department_id = request.args.get('department_id', type=int)
    transaction_type = request.args.get('transaction_type')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = BudgetTransaction.query.join(AttendanceBudget)
    
    if current_user.is_manager and not current_user.is_hr and not current_user.is_admin:
        if current_user.department_id:
            query = query.filter(AttendanceBudget.department_id == current_user.department_id)
    
    if department_id:
        query = query.filter(AttendanceBudget.department_id == department_id)
    
    if transaction_type:
        query = query.filter(BudgetTransaction.transaction_type == transaction_type)
    
    if start_date:
        try:
            start = datetime.strptime(start_date, '%Y-%m-%d')
            query = query.filter(BudgetTransaction.created_at >= start)
        except ValueError:
            pass
    
    if end_date:
        try:
            end = datetime.strptime(end_date, '%Y-%m-%d') + timedelta(days=1)
            query = query.filter(BudgetTransaction.created_at < end)
        except ValueError:
            pass
    
    pagination = query.order_by(BudgetTransaction.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )
    
    transactions = pagination.items
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'transactions': [{
                'id': t.id,
                'budget_id': t.budget_id,
                'department_name': t.budget.department.name,
                'user_name': t.user.name if t.user else None,
                'transaction_type': t.transaction_type,
                'amount': t.amount,
                'description': t.description,
                'is_freeze': t.is_freeze,
                'is_release': t.is_release,
                'created_at': t.created_at.isoformat()
            } for t in transactions],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('budget/transactions.html',
                          transactions=transactions,
                          pagination=pagination,
                          departments=departments,
                          department_id=department_id,
                          transaction_type=transaction_type,
                          start_date=start_date,
                          end_date=end_date)
