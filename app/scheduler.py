from flask_apscheduler import APScheduler
from datetime import datetime, date, timedelta
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, and_
from app import db
from app.models import (
    User, Department, AttendanceRecord, LeaveRequest,
    OvertimeRequest, ExceptionAttendance, Notification,
    AttendanceStatistics, AttendanceBudget, BudgetTransaction,
    EquipmentReservation
)

scheduler = APScheduler()

class SchedulerConfig:
    SCHEDULER_API_ENABLED = True
    SCHEDULER_TIMEZONE = 'Asia/Shanghai'

def check_absent_records(app):
    with app.app_context():
        today = date.today()
        yesterday = today - timedelta(days=1)
        
        if today.weekday() >= 5:
            return
        
        users = User.query.filter_by(is_active=True).all()
        
        for user in users:
            record = AttendanceRecord.query.filter_by(
                user_id=user.id,
                date=yesterday
            ).first()
            
            if not record:
                record = AttendanceRecord(
                    user_id=user.id,
                    date=yesterday,
                    status='absent',
                    is_absent=True
                )
                db.session.add(record)
            elif not record.check_in_time and not record.check_out_time:
                record.is_absent = True
                record.status = 'absent'
            
            db.session.commit()
            
            if record and record.is_absent:
                existing_notif = Notification.query.filter_by(
                    user_id=user.id,
                    notification_type='late_alert',
                    reference_type='absent_alert',
                    reference_id=yesterday.toordinal()
                ).first()
                
                if not existing_notif:
                    notification = Notification(
                        user_id=user.id,
                        notification_type='late_alert',
                        title='缺勤提醒',
                        message=f'您 {yesterday.strftime("%Y-%m-%d")} 被记录为缺勤，请及时确认或提交异常考勤申诉。',
                        reference_type='absent_alert',
                        reference_id=yesterday.toordinal()
                    )
                    db.session.add(notification)
                    db.session.commit()

def check_expired_leaves(app):
    with app.app_context():
        today = date.today()
        
        pending_leaves = LeaveRequest.query.filter(
            LeaveRequest.status == 'pending',
            LeaveRequest.end_date < today,
            LeaveRequest.is_expired == False
        ).all()
        
        for leave in pending_leaves:
            leave.is_expired = True
            leave.expiration_reminder_sent = True
            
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
                manager_notif = Notification(
                    user_id=leave.user.department.manager.id,
                    notification_type='leave_expired',
                    title='员工请假申请过期提醒',
                    message=f'员工 {leave.user.name} 的请假申请已过期未处理，请及时关注。',
                    reference_id=leave.id,
                    reference_type='leave'
                )
                db.session.add(manager_notif)
            
            db.session.commit()

def check_pending_overtimes(app):
    with app.app_context():
        today = date.today()
        reminder_threshold_days = 2
        
        pending_overtimes = OvertimeRequest.query.filter(
            OvertimeRequest.status == 'pending',
            OvertimeRequest.created_at <= today - timedelta(days=reminder_threshold_days),
            OvertimeRequest.reminder_sent == False
        ).all()
        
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
            db.session.commit()

def generate_monthly_statistics(app):
    with app.app_context():
        today = date.today()
        
        if today.day != 1:
            return
        
        last_month = today - relativedelta(months=1)
        year = last_month.year
        month = last_month.month
        
        first_day = date(year, month, 1)
        if month == 12:
            last_day = date(year + 1, 1, 1) - timedelta(days=1)
        else:
            last_day = date(year, month + 1, 1) - timedelta(days=1)
        
        users = User.query.filter_by(is_active=True).all()
        
        for user in users:
            records_query = db.session.query(
                func.count(AttendanceRecord.id).label('total_days'),
                func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
                func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
                func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count'),
                func.sum(AttendanceRecord.work_duration).label('total_work_duration')
            ).filter(
                AttendanceRecord.user_id == user.id,
                AttendanceRecord.date >= first_day,
                AttendanceRecord.date <= last_day
            ).first()
            
            leave_query = db.session.query(
                func.sum(LeaveRequest.total_days).label('total_leave_days')
            ).filter(
                LeaveRequest.user_id == user.id,
                LeaveRequest.status == 'approved',
                LeaveRequest.start_date >= first_day,
                LeaveRequest.start_date <= last_day
            ).first()
            
            overtime_query = db.session.query(
                func.sum(OvertimeRequest.total_hours).label('total_overtime_hours')
            ).filter(
                OvertimeRequest.user_id == user.id,
                OvertimeRequest.status == 'approved',
                OvertimeRequest.date >= first_day,
                OvertimeRequest.date <= last_day
            ).first()
            
            stats = AttendanceStatistics.query.filter_by(
                user_id=user.id,
                year=year,
                month=month
            ).first()
            
            if not stats:
                stats = AttendanceStatistics(
                    user_id=user.id,
                    year=year,
                    month=month
                )
                db.session.add(stats)
            
            stats.total_work_days = records_query.total_days or 0
            stats.actual_work_days = (records_query.total_days or 0) - (records_query.absent_count or 0)
            stats.late_count = records_query.late_count or 0
            stats.early_leave_count = records_query.early_leave_count or 0
            stats.absent_count = records_query.absent_count or 0
            stats.leave_days = leave_query.total_leave_days or 0
            stats.overtime_hours = overtime_query.total_overtime_hours or 0
            stats.full_attendance = (
                stats.late_count == 0 and 
                stats.early_leave_count == 0 and 
                stats.absent_count == 0
            )
            
            if stats.total_work_days > 0:
                attended_days = stats.total_work_days - stats.absent_count
                stats.attendance_rate = (attended_days / stats.total_work_days) * 100
            else:
                stats.attendance_rate = 100
            
            db.session.commit()

def initialize_monthly_budgets(app):
    with app.app_context():
        today = date.today()
        
        if today.day != 1:
            return
        
        departments = Department.query.all()
        
        for dept in departments:
            existing = AttendanceBudget.query.filter_by(
                department_id=dept.id,
                year=today.year,
                month=today.month
            ).first()
            
            if not existing:
                employee_count = dept.users.filter_by(is_active=True).count()
                total_budget = employee_count * 200 * 1.5
                
                budget = AttendanceBudget(
                    department_id=dept.id,
                    year=today.year,
                    month=today.month,
                    total_budget=total_budget,
                    frozen_amount=0,
                    used_amount=0,
                    remaining_budget=total_budget,
                    full_attendance_bonus_per_person=200,
                    late_penalty_amount=50,
                    absent_penalty_amount=200
                )
                db.session.add(budget)
                db.session.commit()

def auto_freeze_full_attendance_bonus(app):
    with app.app_context():
        today = date.today()
        
        if today.day != 5:
            return
        
        budgets = AttendanceBudget.query.filter_by(
            year=today.year,
            month=today.month,
            status='active'
        ).all()
        
        for budget in budgets:
            dept = budget.department
            if not dept:
                continue
            
            employees = dept.users.filter_by(is_active=True).all()
            freeze_amount = len(employees) * budget.full_attendance_bonus_per_person
            
            if budget.frozen_amount >= freeze_amount:
                continue
            
            if budget.remaining_budget >= freeze_amount:
                budget.frozen_amount += freeze_amount
                budget.remaining_budget -= freeze_amount
                
                transaction = BudgetTransaction(
                    budget_id=budget.id,
                    transaction_type='auto_freeze',
                    amount=freeze_amount,
                    description=f'系统自动冻结全勤奖额度：{len(employees)}人 × {budget.full_attendance_bonus_per_person}元',
                    is_freeze=True
                )
                db.session.add(transaction)
                db.session.commit()

def auto_calculate_full_attendance(app):
    with app.app_context():
        today = date.today()
        
        last_month = today - relativedelta(months=1)
        year = last_month.year
        month = last_month.month
        
        if today.day != 3:
            return
        
        budgets = AttendanceBudget.query.filter_by(
            year=year,
            month=month,
            status='active'
        ).all()
        
        for budget in budgets:
            dept = budget.department
            if not dept:
                continue
            
            employees = dept.users.filter_by(is_active=True).all()
            
            full_attendance_count = 0
            release_amount = 0
            
            for emp in employees:
                stats = AttendanceStatistics.query.filter_by(
                    user_id=emp.id,
                    year=year,
                    month=month
                ).first()
                
                if stats:
                    is_full_attendance = stats.full_attendance
                else:
                    first_day = date(year, month, 1)
                    if month == 12:
                        last_day = date(year + 1, 1, 1) - timedelta(days=1)
                    else:
                        last_day = date(year, month + 1, 1) - timedelta(days=1)
                    
                    records_query = db.session.query(
                        func.sum(AttendanceRecord.is_late.cast(db.Integer)).label('late_count'),
                        func.sum(AttendanceRecord.is_early_leave.cast(db.Integer)).label('early_leave_count'),
                        func.sum(AttendanceRecord.is_absent.cast(db.Integer)).label('absent_count')
                    ).filter(
                        AttendanceRecord.user_id == emp.id,
                        AttendanceRecord.date >= first_day,
                        AttendanceRecord.date <= last_day
                    ).first()
                    
                    late_count = records_query.late_count or 0
                    early_leave_count = records_query.early_leave_count or 0
                    absent_count = records_query.absent_count or 0
                    
                    is_full_attendance = (late_count == 0 and early_leave_count == 0 and absent_count == 0)
                
                if is_full_attendance:
                    full_attendance_count += 1
                else:
                    release_amount += budget.full_attendance_bonus_per_person
            
            if release_amount > 0 and budget.frozen_amount >= release_amount:
                budget.frozen_amount -= release_amount
                budget.remaining_budget += release_amount
                
                transaction = BudgetTransaction(
                    budget_id=budget.id,
                    transaction_type='auto_release',
                    amount=release_amount,
                    description=f'系统自动释放非全勤员工冻结额度：{len(employees) - full_attendance_count}人 × {budget.full_attendance_bonus_per_person}元',
                    is_release=True
                )
                db.session.add(transaction)
            
            budget.last_calculated_at = datetime.utcnow()
            db.session.commit()

def check_equipment_reservations(app):
    with app.app_context():
        now = datetime.now()
        today = now.date()
        current_time = now.time()
        
        expired_reservations = EquipmentReservation.query.filter(
            EquipmentReservation.status == 'in_use',
            EquipmentReservation.reservation_date == today,
            EquipmentReservation.end_time < current_time
        ).all()
        
        for res in expired_reservations:
            res.status = 'completed'
            res.actual_end_time = now
            db.session.commit()

def send_daily_reminders(app):
    with app.app_context():
        today = date.today()
        now = datetime.now()
        
        users = User.query.filter_by(is_active=True).all()
        
        for user in users:
            record = AttendanceRecord.query.filter_by(
                user_id=user.id,
                date=today
            ).first()
            
            if not record or not record.check_in_time:
                if now.hour >= 10 and now.hour < 12:
                    existing_notif = Notification.query.filter_by(
                        user_id=user.id,
                        notification_type='late_alert',
                        reference_type='daily_check_in_reminder',
                        reference_id=today.toordinal()
                    ).first()
                    
                    if not existing_notif:
                        notification = Notification(
                            user_id=user.id,
                            notification_type='late_alert',
                            title='打卡提醒',
                            message=f'您今天尚未打卡上班，请及时打卡或提交异常考勤申诉。',
                            reference_type='daily_check_in_reminder',
                            reference_id=today.toordinal()
                        )
                        db.session.add(notification)
                        db.session.commit()
            
            if record and record.check_in_time and not record.check_out_time:
                if now.hour >= 19 and now.hour < 21:
                    existing_notif = Notification.query.filter_by(
                        user_id=user.id,
                        notification_type='late_alert',
                        reference_type='daily_check_out_reminder',
                        reference_id=today.toordinal()
                    ).first()
                    
                    if not existing_notif:
                        notification = Notification(
                            user_id=user.id,
                            notification_type='late_alert',
                            title='下班打卡提醒',
                            message=f'您今天尚未打卡下班，请及时打卡。',
                            reference_type='daily_check_out_reminder',
                            reference_id=today.toordinal()
                        )
                        db.session.add(notification)
                        db.session.commit()

def init_scheduler(app):
    scheduler.init_app(app)
    
    if not app.config.get('TESTING', False):
        scheduler.add_job(
            id='check_absent_records',
            func=check_absent_records,
            args=[app],
            trigger='cron',
            hour=9,
            minute=0
        )
        
        scheduler.add_job(
            id='check_expired_leaves',
            func=check_expired_leaves,
            args=[app],
            trigger='cron',
            hour=8,
            minute=0
        )
        
        scheduler.add_job(
            id='check_pending_overtimes',
            func=check_pending_overtimes,
            args=[app],
            trigger='cron',
            hour=10,
            minute=0
        )
        
        scheduler.add_job(
            id='generate_monthly_statistics',
            func=generate_monthly_statistics,
            args=[app],
            trigger='cron',
            day=1,
            hour=2,
            minute=0
        )
        
        scheduler.add_job(
            id='initialize_monthly_budgets',
            func=initialize_monthly_budgets,
            args=[app],
            trigger='cron',
            day=1,
            hour=0,
            minute=0
        )
        
        scheduler.add_job(
            id='auto_freeze_full_attendance_bonus',
            func=auto_freeze_full_attendance_bonus,
            args=[app],
            trigger='cron',
            day=5,
            hour=1,
            minute=0
        )
        
        scheduler.add_job(
            id='auto_calculate_full_attendance',
            func=auto_calculate_full_attendance,
            args=[app],
            trigger='cron',
            day=3,
            hour=3,
            minute=0
        )
        
        scheduler.add_job(
            id='check_equipment_reservations',
            func=check_equipment_reservations,
            args=[app],
            trigger='interval',
            minutes=30
        )
        
        scheduler.add_job(
            id='send_daily_reminders',
            func=send_daily_reminders,
            args=[app],
            trigger='cron',
            hour='10,19',
            minute=0
        )
        
        scheduler.start()
    
    return scheduler
