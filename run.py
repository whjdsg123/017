#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
from app import create_app, db
from app.models import (
    User, Department, AttendanceRecord, LeaveType, LeaveRequest,
    OvertimeType, OvertimeRequest, AttendanceBudget, BudgetTransaction,
    ExceptionAttendance, EquipmentType, Equipment, EquipmentReservation,
    Notification, InternalMessage, AttendanceStatistics
)
from flask_migrate import Migrate

app = create_app(os.getenv('FLASK_CONFIG') or 'default')
migrate = Migrate(app, db)

@app.shell_context_processor
def make_shell_context():
    return dict(
        db=db,
        User=User,
        Department=Department,
        AttendanceRecord=AttendanceRecord,
        LeaveType=LeaveType,
        LeaveRequest=LeaveRequest,
        OvertimeType=OvertimeType,
        OvertimeRequest=OvertimeRequest,
        AttendanceBudget=AttendanceBudget,
        BudgetTransaction=BudgetTransaction,
        ExceptionAttendance=ExceptionAttendance,
        EquipmentType=EquipmentType,
        Equipment=Equipment,
        EquipmentReservation=EquipmentReservation,
        Notification=Notification,
        InternalMessage=InternalMessage,
        AttendanceStatistics=AttendanceStatistics
    )

@app.cli.command()
def initdb():
    """Initialize the database."""
    db.create_all()
    print('Database initialized.')

@app.cli.command()
def seed():
    """Seed the database with initial data."""
    from datetime import datetime, date
    
    if Department.query.filter_by(name='技术部').first():
        print('Database already seeded.')
        return
    
    dept_tech = Department(name='技术部', description='技术研发部门')
    dept_hr = Department(name='人事部', description='人力资源部门')
    dept_admin = Department(name='行政部', description='行政管理部门')
    dept_finance = Department(name='财务部', description='财务部门')
    
    db.session.add_all([dept_tech, dept_hr, dept_admin, dept_finance])
    db.session.commit()
    
    admin = User(
        employee_id='EMP0001',
        username='admin',
        email='admin@company.com',
        phone='13800000001',
        name='系统管理员',
        gender='男',
        position='系统管理员',
        job_level=10,
        department_id=dept_admin.id,
        is_active=True,
        is_admin=True,
        is_hr=False,
        is_manager=False,
        join_date=date(2020, 1, 1)
    )
    admin.password = 'admin123'
    
    hr_manager = User(
        employee_id='EMP0002',
        username='hr_manager',
        email='hr@company.com',
        phone='13800000002',
        name='张HR',
        gender='女',
        position='人事经理',
        job_level=6,
        department_id=dept_hr.id,
        is_active=True,
        is_admin=False,
        is_hr=True,
        is_manager=True,
        join_date=date(2020, 3, 15)
    )
    hr_manager.password = 'hr123456'
    
    tech_manager = User(
        employee_id='EMP0003',
        username='tech_manager',
        email='tech@company.com',
        phone='13800000003',
        name='李技术',
        gender='男',
        position='技术经理',
        job_level=6,
        department_id=dept_tech.id,
        is_active=True,
        is_admin=False,
        is_hr=False,
        is_manager=True,
        join_date=date(2020, 5, 20)
    )
    tech_manager.password = 'tech123456'
    
    employee1 = User(
        employee_id='EMP0004',
        username='employee1',
        email='employee1@company.com',
        phone='13800000004',
        name='王开发',
        gender='男',
        position='高级开发工程师',
        job_level=4,
        department_id=dept_tech.id,
        is_active=True,
        is_admin=False,
        is_hr=False,
        is_manager=False,
        join_date=date(2021, 2, 10)
    )
    employee1.password = '123456'
    
    employee2 = User(
        employee_id='EMP0005',
        username='employee2',
        email='employee2@company.com',
        phone='13800000005',
        name='赵设计',
        gender='女',
        position='UI设计师',
        job_level=3,
        department_id=dept_tech.id,
        is_active=True,
        is_admin=False,
        is_hr=False,
        is_manager=False,
        join_date=date(2021, 6, 1)
    )
    employee2.password = '123456'
    
    dept_hr.manager_id = hr_manager.id
    dept_tech.manager_id = tech_manager.id
    dept_admin.manager_id = admin.id
    
    db.session.add_all([admin, hr_manager, tech_manager, employee1, employee2])
    db.session.commit()
    
    leave_annual = LeaveType(
        name='年假',
        code='annual',
        description='带薪年假',
        default_days=10,
        is_paid=True,
        requires_approval=True
    )
    
    leave_sick = LeaveType(
        name='病假',
        code='sick',
        description='病假',
        default_days=0,
        is_paid=False,
        requires_approval=True
    )
    
    leave_personal = LeaveType(
        name='事假',
        code='personal',
        description='事假',
        default_days=0,
        is_paid=False,
        requires_approval=True
    )
    
    leave_marriage = LeaveType(
        name='婚假',
        code='marriage',
        description='婚假',
        default_days=10,
        is_paid=True,
        requires_approval=True
    )
    
    leave_maternity = LeaveType(
        name='产假',
        code='maternity',
        description='产假',
        default_days=158,
        is_paid=True,
        requires_approval=True
    )
    
    db.session.add_all([leave_annual, leave_sick, leave_personal, leave_marriage, leave_maternity])
    db.session.commit()
    
    ot_normal = OvertimeType(
        name='平日加班',
        code='weekday',
        description='工作日加班',
        pay_rate=1.5,
        is_active=True
    )
    
    ot_weekend = OvertimeType(
        name='周末加班',
        code='weekend',
        description='周末加班',
        pay_rate=2.0,
        is_active=True
    )
    
    ot_holiday = OvertimeType(
        name='节假日加班',
        code='holiday',
        description='法定节假日加班',
        pay_rate=3.0,
        is_active=True
    )
    
    db.session.add_all([ot_normal, ot_weekend, ot_holiday])
    db.session.commit()
    
    eq_type_attendance = EquipmentType(
        name='考勤机',
        code='attendance_machine',
        description='考勤打卡设备',
        min_job_level=1,
        is_active=True
    )
    
    eq_type_meeting = EquipmentType(
        name='会议室',
        code='meeting_room',
        description='会议预约',
        min_job_level=2,
        is_active=True
    )
    
    eq_type_projector = EquipmentType(
        name='投影仪',
        code='projector',
        description='投影设备',
        min_job_level=3,
        is_active=True
    )
    
    db.session.add_all([eq_type_attendance, eq_type_meeting, eq_type_projector])
    db.session.commit()
    
    eq_att_1 = Equipment(
        name='一楼考勤机',
        equipment_type_id=eq_type_attendance.id,
        code='ATT-001',
        location='办公楼一楼大厅',
        description='主要入口考勤设备',
        status='available',
        is_active=True
    )
    
    eq_att_2 = Equipment(
        name='二楼考勤机',
        equipment_type_id=eq_type_attendance.id,
        code='ATT-002',
        location='办公楼二楼大厅',
        description='技术部楼层考勤设备',
        status='available',
        is_active=True
    )
    
    eq_meeting_1 = Equipment(
        name='小会议室A',
        equipment_type_id=eq_type_meeting.id,
        code='MR-001',
        location='办公楼三楼',
        description='可容纳6人，配有白板',
        status='available',
        is_active=True
    )
    
    eq_meeting_2 = Equipment(
        name='大会议室B',
        equipment_type_id=eq_type_meeting.id,
        code='MR-002',
        location='办公楼三楼',
        description='可容纳20人，配有投影设备',
        status='available',
        is_active=True
    )
    
    eq_projector_1 = Equipment(
        name='便携投影仪',
        equipment_type_id=eq_type_projector.id,
        code='PRJ-001',
        location='行政部仓库',
        description='高清便携投影仪',
        status='available',
        is_active=True
    )
    
    db.session.add_all([eq_att_1, eq_att_2, eq_meeting_1, eq_meeting_2, eq_projector_1])
    db.session.commit()
    
    print('Database seeded successfully.')
    print('')
    print('Default accounts:')
    print('  - Admin: username=admin, password=admin123 (系统管理员)')
    print('  - HR: username=hr_manager, password=hr123456 (人事经理)')
    print('  - Manager: username=tech_manager, password=tech123456 (技术经理)')
    print('  - Employee: username=employee1, password=123456 (普通员工)')
    print('  - Employee: username=employee2, password=123456 (普通员工)')

@app.cli.command()
def test():
    """Run the unit tests."""
    import unittest
    tests = unittest.TestLoader().discover('tests')
    unittest.TextTestRunner(verbosity=2).run(tests)

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
