from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import List, Dict, Optional, Tuple
from app import db
from app.models import ExceptionAttendance, User

try:
    from fuzzywuzzy import fuzz
    FUZZY_AVAILABLE = True
except ImportError:
    FUZZY_AVAILABLE = False

class SmartDuplicateChecker:
    
    SIMILARITY_THRESHOLD = 70
    DATE_RANGE_DAYS = 3
    
    @staticmethod
    def calculate_text_similarity(text1: str, text2: str) -> int:
        if not text1 or not text2:
            return 0
        
        if FUZZY_AVAILABLE:
            return fuzz.token_sort_ratio(text1, text2)
        else:
            return int(SequenceMatcher(None, text1.lower(), text2.lower()).ratio() * 100)
    
    @staticmethod
    def find_potential_duplicates(
        user_id: int,
        exception_date: date,
        exception_type: str,
        description: str,
        exclude_id: Optional[int] = None
    ) -> List[Dict]:
        
        start_date = exception_date - timedelta(days=SmartDuplicateChecker.DATE_RANGE_DAYS)
        end_date = exception_date + timedelta(days=SmartDuplicateChecker.DATE_RANGE_DAYS)
        
        query = ExceptionAttendance.query.filter(
            ExceptionAttendance.user_id == user_id,
            ExceptionAttendance.date >= start_date,
            ExceptionAttendance.date <= end_date,
            ExceptionAttendance.status.in_(['pending', 'approved', 'duplicate'])
        )
        
        if exclude_id:
            query = query.filter(ExceptionAttendance.id != exclude_id)
        
        existing_exceptions = query.all()
        
        potential_duplicates = []
        
        for exc in existing_exceptions:
            duplicate_info = SmartDuplicateChecker._analyze_duplicate(
                exc,
                exception_date,
                exception_type,
                description
            )
            
            if duplicate_info['is_duplicate']:
                potential_duplicates.append(duplicate_info)
        
        potential_duplicates.sort(key=lambda x: x['confidence'], reverse=True)
        
        return potential_duplicates
    
    @staticmethod
    def _analyze_duplicate(
        existing: ExceptionAttendance,
        new_date: date,
        new_type: str,
        new_description: str
    ) -> Dict:
        
        factors = {
            'same_date': 0,
            'date_nearby': 0,
            'same_type': 0,
            'description_similarity': 0,
            'confidence': 0,
            'is_duplicate': False,
            'reasons': []
        }
        
        factors['existing_id'] = existing.id
        factors['existing_date'] = existing.date.isoformat()
        factors['existing_type'] = existing.exception_type
        factors['existing_description'] = existing.description
        
        if existing.date == new_date:
            factors['same_date'] = 40
            factors['reasons'].append('相同日期')
        elif abs((existing.date - new_date).days) <= SmartDuplicateChecker.DATE_RANGE_DAYS:
            factors['date_nearby'] = 20
            days_diff = abs((existing.date - new_date).days)
            factors['reasons'].append(f'日期相近（相差{days_diff}天）')
        
        if existing.exception_type == new_type:
            factors['same_type'] = 30
            factors['reasons'].append('相同异常类型')
        
        factors['description_similarity'] = SmartDuplicateChecker.calculate_text_similarity(
            existing.description,
            new_description
        )
        
        if factors['description_similarity'] >= 80:
            factors['reasons'].append(f'描述高度相似（{factors["description_similarity"]}%）')
        elif factors['description_similarity'] >= SmartDuplicateChecker.SIMILARITY_THRESHOLD:
            factors['reasons'].append(f'描述相似（{factors["description_similarity"]}%）')
        
        factors['confidence'] = (
            factors['same_date'] +
            factors['date_nearby'] +
            factors['same_type'] +
            (factors['description_similarity'] * 0.4)
        )
        
        if factors['confidence'] >= 50:
            factors['is_duplicate'] = True
        
        if (factors['same_date'] > 0 and factors['same_type'] > 0):
            factors['is_duplicate'] = True
            factors['confidence'] = max(factors['confidence'], 90)
        
        return factors
    
    @staticmethod
    def check_and_mark_duplicates(
        user_id: int,
        exception_date: date,
        exception_type: str,
        description: str,
        new_exception_id: int
    ) -> Tuple[bool, List[Dict]]:
        
        duplicates = SmartDuplicateChecker.find_potential_duplicates(
            user_id=user_id,
            exception_date=exception_date,
            exception_type=exception_type,
            description=description,
            exclude_id=new_exception_id
        )
        
        if duplicates:
            primary_duplicate = duplicates[0]
            
            new_exception = ExceptionAttendance.query.get(new_exception_id)
            if new_exception:
                new_exception.is_duplicate = True
                new_exception.duplicate_of_id = primary_duplicate['existing_id']
                db.session.commit()
            
            return True, duplicates
        
        return False, []
    
    @staticmethod
    def scan_all_for_duplicates(days_back: int = 7) -> List[Dict]:
        from datetime import datetime
        
        cutoff_date = date.today() - timedelta(days=days_back)
        
        recent_exceptions = ExceptionAttendance.query.filter(
            ExceptionAttendance.date >= cutoff_date,
            ExceptionAttendance.status.in_(['pending', 'approved'])
        ).order_by(ExceptionAttendance.date.desc()).all()
        
        all_duplicates = []
        checked_pairs = set()
        
        for i, exc1 in enumerate(recent_exceptions):
            for j, exc2 in enumerate(recent_exceptions[i+1:], i+1):
                pair_key = tuple(sorted([exc1.id, exc2.id]))
                
                if pair_key in checked_pairs:
                    continue
                
                checked_pairs.add(pair_key)
                
                if exc1.user_id != exc2.user_id:
                    continue
                
                duplicate_info = SmartDuplicateChecker._analyze_duplicate(
                    exc1,
                    exc2.date,
                    exc2.exception_type,
                    exc2.description
                )
                
                if duplicate_info['is_duplicate']:
                    all_duplicates.append({
                        'exception1_id': exc1.id,
                        'exception2_id': exc2.id,
                        'user_id': exc1.user_id,
                        'user_name': exc1.user.name if exc1.user else None,
                        'confidence': duplicate_info['confidence'],
                        'reasons': duplicate_info['reasons']
                    })
        
        return all_duplicates

class DuplicateResolutionService:
    
    @staticmethod
    def resolve_as_duplicate(
        duplicate_id: int,
        original_id: int,
        resolver_id: int
    ) -> Dict:
        
        duplicate = ExceptionAttendance.query.get(duplicate_id)
        original = ExceptionAttendance.query.get(original_id)
        
        if not duplicate or not original:
            return {'success': False, 'error': '无效的异常记录ID'}
        
        if duplicate.user_id != original.user_id:
            return {'success': False, 'error': '不能将不同用户的记录标记为重复'}
        
        duplicate.is_duplicate = True
        duplicate.duplicate_of_id = original_id
        duplicate.status = 'duplicate'
        duplicate.hr_reviewer_id = resolver_id
        duplicate.reviewed_at = datetime.utcnow()
        duplicate.hr_comment = f'系统/人工判定为重复申请，原始申请ID: {original_id}'
        
        db.session.commit()
        
        return {
            'success': True,
            'message': f'已将申请 #{duplicate_id} 标记为 #{original_id} 的重复申请'
        }
    
    @staticmethod
    def merge_duplicates(
        primary_id: int,
        duplicate_ids: List[int],
        resolver_id: int
    ) -> Dict:
        
        primary = ExceptionAttendance.query.get(primary_id)
        if not primary:
            return {'success': False, 'error': '主记录不存在'}
        
        merged_descriptions = [primary.description]
        merged_proofs = [primary.proof_url] if primary.proof_url else []
        
        for dup_id in duplicate_ids:
            duplicate = ExceptionAttendance.query.get(dup_id)
            if duplicate and duplicate.user_id == primary.user_id:
                if duplicate.description:
                    merged_descriptions.append(duplicate.description)
                if duplicate.proof_url:
                    merged_proofs.append(duplicate.proof_url)
                
                duplicate.is_duplicate = True
                duplicate.duplicate_of_id = primary_id
                duplicate.status = 'merged'
                duplicate.hr_reviewer_id = resolver_id
                duplicate.reviewed_at = datetime.utcnow()
        
        primary.description = '\n\n--- 合并内容 ---\n'.join(merged_descriptions)
        if merged_proofs:
            primary.proof_url = '; '.join(filter(None, merged_proofs))
        
        db.session.commit()
        
        return {
            'success': True,
            'message': f'已合并 {len(duplicate_ids)} 个重复申请到 #{primary_id}',
            'merged_count': len(duplicate_ids)
        }
