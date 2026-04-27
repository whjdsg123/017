from datetime import datetime, date, time
from typing import Dict, List, Optional, Any
from app import db
from app.models import User, AttendanceRecord, Equipment, Notification

class AttendanceMachineService:
    
    MACHINE_STATUS_MAP = {
        'online': '在线',
        'offline': '离线',
        'maintenance': '维护中',
        'error': '故障'
    }
    
    @staticmethod
    def get_machine_by_code(machine_code: str) -> Optional[Equipment]:
        return Equipment.query.filter_by(
            code=machine_code,
            is_active=True
        ).first()
    
    @staticmethod
    def get_machine_by_id(machine_id: int) -> Optional[Equipment]:
        return Equipment.query.filter_by(
            id=machine_id,
            is_active=True
        ).first()
    
    @staticmethod
    def verify_employee(employee_id: str) -> Optional[User]:
        return User.query.filter_by(
            employee_id=employee_id,
            is_active=True
        ).first()
    
    @staticmethod
    def verify_card(card_number: str) -> Optional[User]:
        return User.query.filter_by(
            employee_id=card_number,
            is_active=True
        ).first()
    
    @staticmethod
    def verify_fingerprint(fingerprint_id: str) -> Optional[User]:
        return User.query.filter_by(
            employee_id=fingerprint_id,
            is_active=True
        ).first()
    
    @staticmethod
    def record_punch(
        machine_code: str,
        employee_id: str,
        punch_time: datetime = None,
        punch_type: str = 'auto',
        verify_method: str = 'card'
    ) -> Dict[str, Any]:
        
        if punch_time is None:
            punch_time = datetime.now()
        
        punch_date = punch_time.date()
        
        machine = AttendanceMachineService.get_machine_by_code(machine_code)
        if not machine:
            return {
                'success': False,
                'error': '无效的考勤机编号',
                'error_code': 'INVALID_MACHINE'
            }
        
        user = AttendanceMachineService.verify_employee(employee_id)
        if not user:
            return {
                'success': False,
                'error': '无效的员工编号',
                'error_code': 'INVALID_EMPLOYEE'
            }
        
        record = AttendanceRecord.query.filter_by(
            user_id=user.id,
            date=punch_date
        ).first()
        
        if not record:
            record = AttendanceRecord(
                user_id=user.id,
                date=punch_date,
                status='incomplete'
            )
            db.session.add(record)
        
        WORK_START_TIME = time(9, 0)
        WORK_END_TIME = time(18, 0)
        TOLERANCE_MINUTES = 10
        
        punch_time_only = punch_time.time()
        
        if punch_type == 'auto':
            if punch_time_only < time(12, 0):
                punch_type = 'check_in'
            else:
                punch_type = 'check_out'
        
        if punch_type == 'check_in':
            if record.check_in_time:
                return {
                    'success': False,
                    'error': '今日已打过上班卡',
                    'error_code': 'ALREADY_CHECKED_IN',
                    'punch_time': record.check_in_time.isoformat()
                }
            
            record.check_in_time = punch_time
            record.check_in_location = machine.location
            record.check_in_method = f'machine_{verify_method}'
            
            from datetime import timedelta
            work_start_datetime = datetime.combine(date.today(), WORK_START_TIME)
            allowed_late_time = (work_start_datetime + timedelta(minutes=TOLERANCE_MINUTES)).time()
            
            record.is_late = punch_time_only > allowed_late_time
            
            if record.is_late:
                notification = Notification(
                    user_id=user.id,
                    notification_type='late_alert',
                    title='迟到提醒',
                    message=f'您今天 {punch_time.strftime("%H:%M")} 通过考勤机打卡上班，已迟到。',
                    reference_type='machine_punch',
                    reference_id=punch_time.toordinal()
                )
                db.session.add(notification)
        
        elif punch_type == 'check_out':
            if record.check_out_time:
                return {
                    'success': False,
                    'error': '今日已打过下班卡',
                    'error_code': 'ALREADY_CHECKED_OUT',
                    'punch_time': record.check_out_time.isoformat()
                }
            
            if not record.check_in_time:
                return {
                    'success': False,
                    'error': '请先打上班卡',
                    'error_code': 'NO_CHECK_IN'
                }
            
            record.check_out_time = punch_time
            record.check_out_location = machine.location
            record.check_out_method = f'machine_{verify_method}'
            
            record.is_early_leave = punch_time_only < WORK_END_TIME
            
            if record.is_early_leave:
                notification = Notification(
                    user_id=user.id,
                    notification_type='early_leave_alert',
                    title='早退提醒',
                    message=f'您今天 {punch_time.strftime("%H:%M")} 通过考勤机打卡下班，已早退。',
                    reference_type='machine_punch',
                    reference_id=punch_time.toordinal()
                )
                db.session.add(notification)
        
        if record.check_in_time and record.check_out_time:
            duration = record.check_out_time - record.check_in_time
            record.work_duration = duration.total_seconds() / 3600
            
            from datetime import time
            lunch_start = datetime.combine(record.check_in_time.date(), time(12, 0))
            lunch_end = datetime.combine(record.check_in_time.date(), time(13, 0))
            
            if record.check_in_time < lunch_end and record.check_out_time > lunch_start:
                overlap_start = max(record.check_in_time, lunch_start)
                overlap_end = min(record.check_out_time, lunch_end)
                lunch_duration = (overlap_end - overlap_start).total_seconds() / 3600
                record.work_duration = max(0, record.work_duration - lunch_duration)
            
            record.is_absent = False
            
            if record.is_late and record.is_early_leave:
                record.status = 'late_and_early'
            elif record.is_late:
                record.status = 'late'
            elif record.is_early_leave:
                record.status = 'early_leave'
            else:
                record.status = 'normal'
        
        elif record.check_in_time:
            record.status = 'incomplete'
            record.is_absent = False
        
        db.session.commit()
        
        return {
            'success': True,
            'punch_type': punch_type,
            'punch_time': punch_time.isoformat(),
            'machine_code': machine_code,
            'machine_location': machine.location,
            'employee_id': employee_id,
            'employee_name': user.name,
            'is_late': record.is_late,
            'is_early_leave': record.is_early_leave,
            'status': record.status
        }
    
    @staticmethod
    def batch_upload_punches(punches: List[Dict]) -> Dict[str, Any]:
        
        results = []
        success_count = 0
        failed_count = 0
        
        for punch in punches:
            result = AttendanceMachineService.record_punch(
                machine_code=punch.get('machine_code', ''),
                employee_id=punch.get('employee_id', ''),
                punch_time=datetime.fromisoformat(punch['punch_time']) if punch.get('punch_time') else None,
                punch_type=punch.get('punch_type', 'auto'),
                verify_method=punch.get('verify_method', 'card')
            )
            
            result['original_punch'] = punch
            results.append(result)
            
            if result.get('success'):
                success_count += 1
            else:
                failed_count += 1
        
        return {
            'success': True,
            'total': len(punches),
            'success_count': success_count,
            'failed_count': failed_count,
            'results': results
        }
    
    @staticmethod
    def get_machine_status(machine_code: str) -> Dict[str, Any]:
        
        machine = AttendanceMachineService.get_machine_by_code(machine_code)
        
        if not machine:
            return {
                'success': False,
                'error': '无效的考勤机编号',
                'error_code': 'INVALID_MACHINE'
            }
        
        import random
        status_options = ['online', 'offline', 'maintenance', 'error']
        weights = [0.9, 0.05, 0.03, 0.02]
        simulated_status = random.choices(status_options, weights=weights, k=1)[0]
        
        today_punches = AttendanceRecord.query.filter(
            AttendanceRecord.date == date.today(),
            AttendanceRecord.check_in_method.like('%machine%')
        ).count()
        
        return {
            'success': True,
            'machine_code': machine.code,
            'machine_name': machine.name,
            'machine_location': machine.location,
            'status': simulated_status,
            'status_text': AttendanceMachineService.MACHINE_STATUS_MAP.get(simulated_status, '未知'),
            'today_punches': today_punches,
            'last_punch_time': datetime.now().isoformat()
        }
    
    @staticmethod
    def sync_machine_data(machine_code: str, sync_type: str = 'all') -> Dict[str, Any]:
        
        machine = AttendanceMachineService.get_machine_by_code(machine_code)
        
        if not machine:
            return {
                'success': False,
                'error': '无效的考勤机编号',
                'error_code': 'INVALID_MACHINE'
            }
        
        users = User.query.filter_by(is_active=True).all()
        
        employee_list = [{
            'employee_id': u.employee_id,
            'name': u.name,
            'department': u.department.name if u.department else None,
            'is_active': u.is_active
        } for u in users]
        
        return {
            'success': True,
            'machine_code': machine_code,
            'sync_type': sync_type,
            'sync_time': datetime.now().isoformat(),
            'employee_count': len(employee_list),
            'employees': employee_list
        }

class AttendanceMachineAPISimulator:
    
    @staticmethod
    def simulate_punch_request(
        machine_code: str,
        card_number: str,
        punch_type: str = 'auto'
    ) -> Dict[str, Any]:
        
        return {
            'machine_code': machine_code,
            'card_number': card_number,
            'punch_time': datetime.now().isoformat(),
            'punch_type': punch_type,
            'verify_method': 'card'
        }
    
    @staticmethod
    def simulate_fingerprint_punch(
        machine_code: str,
        fingerprint_id: str,
        punch_type: str = 'auto'
    ) -> Dict[str, Any]:
        
        return {
            'machine_code': machine_code,
            'fingerprint_id': fingerprint_id,
            'punch_time': datetime.now().isoformat(),
            'punch_type': punch_type,
            'verify_method': 'fingerprint'
        }
    
    @staticmethod
    def simulate_face_punch(
        machine_code: str,
        face_id: str,
        punch_type: str = 'auto'
    ) -> Dict[str, Any]:
        
        return {
            'machine_code': machine_code,
            'face_id': face_id,
            'punch_time': datetime.now().isoformat(),
            'punch_type': punch_type,
            'verify_method': 'face'
        }
