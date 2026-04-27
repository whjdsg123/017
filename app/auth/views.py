from flask import render_template, redirect, url_for, flash, request, session, jsonify
from flask_login import login_user, logout_user, login_required, current_user
from datetime import datetime, timedelta
from functools import wraps
from app import db
from app.auth import auth
from app.models import User, Department
import jwt
from flask import current_app

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                return jsonify({'error': '请先登录'}), 401
            has_role = False
            if 'admin' in roles and current_user.is_admin:
                has_role = True
            if 'hr' in roles and current_user.is_hr:
                has_role = True
            if 'manager' in roles and current_user.is_manager:
                has_role = True
            if 'employee' in roles:
                has_role = True
            if not has_role:
                return jsonify({'error': '权限不足'}), 403
            return f(*args, **kwargs)
        return decorated_function
    return decorator

@auth.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        username = request.form.get('username') or request.json.get('username')
        password = request.form.get('password') or request.json.get('password')
        remember = request.form.get('remember') or request.json.get('remember', False)
        
        user = User.query.filter_by(username=username).first()
        
        if user is None or not user.verify_password(password):
            if request.is_json or request.headers.get('Content-Type') == 'application/json':
                return jsonify({'error': '用户名或密码错误'}), 401
            flash('用户名或密码错误', 'danger')
            return redirect(url_for('auth.login'))
        
        if not user.is_active:
            if request.is_json:
                return jsonify({'error': '账户已被禁用'}), 403
            flash('账户已被禁用', 'danger')
            return redirect(url_for('auth.login'))
        
        login_user(user, remember=remember)
        
        next_page = request.args.get('next')
        if not next_page or not next_page.startswith('/'):
            next_page = url_for('main.index')
        
        if request.is_json or request.headers.get('Content-Type') == 'application/json':
            token = jwt.encode({
                'user_id': user.id,
                'exp': datetime.utcnow() + timedelta(hours=12)
            }, current_app.config['JWT_SECRET_KEY'], algorithm='HS256')
            
            return jsonify({
                'success': True,
                'message': '登录成功',
                'token': token,
                'user': {
                    'id': user.id,
                    'username': user.username,
                    'name': user.name,
                    'employee_id': user.employee_id,
                    'email': user.email,
                    'is_admin': user.is_admin,
                    'is_hr': user.is_hr,
                    'is_manager': user.is_manager
                }
            })
        
        flash(f'欢迎回来，{user.name}！', 'success')
        return redirect(next_page)
    
    return render_template('auth/login.html')

@auth.route('/logout')
@login_required
def logout():
    logout_user()
    if request.is_json:
        return jsonify({'success': True, 'message': '已成功登出'})
    flash('您已成功登出', 'info')
    return redirect(url_for('auth.login'))

@auth.route('/profile')
@login_required
def profile():
    return render_template('auth/profile.html', user=current_user)

@auth.route('/profile', methods=['POST'])
@login_required
def update_profile():
    data = request.form if request.form else request.json
    
    current_user.name = data.get('name', current_user.name)
    current_user.email = data.get('email', current_user.email)
    current_user.phone = data.get('phone', current_user.phone)
    
    password = data.get('password')
    if password:
        current_user.password = password
    
    db.session.commit()
    
    if request.is_json:
        return jsonify({'success': True, 'message': '个人信息已更新'})
    
    flash('个人信息已更新', 'success')
    return redirect(url_for('auth.profile'))

@auth.route('/users')
@login_required
@role_required('admin', 'hr')
def list_users():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    department_id = request.args.get('department_id', type=int)
    
    query = User.query
    if department_id:
        query = query.filter_by(department_id=department_id)
    
    pagination = query.order_by(User.employee_id).paginate(
        page=page, per_page=per_page, error_out=False
    )
    users = pagination.items
    
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'users': [{
                'id': u.id,
                'employee_id': u.employee_id,
                'username': u.username,
                'name': u.name,
                'email': u.email,
                'position': u.position,
                'department': u.department.name if u.department else None,
                'is_active': u.is_active
            } for u in users],
            'total': pagination.total,
            'pages': pagination.pages,
            'current_page': page
        })
    
    return render_template('auth/users.html', users=users, pagination=pagination, 
                          departments=departments, current_department=department_id)

@auth.route('/users/create', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'hr')
def create_user():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        if User.query.filter_by(username=data['username']).first():
            if request.is_json:
                return jsonify({'error': '用户名已存在'}), 400
            flash('用户名已存在', 'danger')
            return redirect(url_for('auth.create_user'))
        
        if User.query.filter_by(email=data['email']).first():
            if request.is_json:
                return jsonify({'error': '邮箱已存在'}), 400
            flash('邮箱已存在', 'danger')
            return redirect(url_for('auth.create_user'))
        
        if User.query.filter_by(employee_id=data['employee_id']).first():
            if request.is_json:
                return jsonify({'error': '员工号已存在'}), 400
            flash('员工号已存在', 'danger')
            return redirect(url_for('auth.create_user'))
        
        user = User(
            employee_id=data['employee_id'],
            username=data['username'],
            email=data['email'],
            name=data['name'],
            phone=data.get('phone'),
            gender=data.get('gender'),
            position=data.get('position'),
            job_level=int(data.get('job_level', 1)),
            department_id=data.get('department_id', type=int) if data.get('department_id') else None,
            is_active=data.get('is_active', True),
            is_admin=data.get('is_admin', False),
            is_hr=data.get('is_hr', False),
            is_manager=data.get('is_manager', False),
            join_date=datetime.strptime(data['join_date'], '%Y-%m-%d').date() if data.get('join_date') else None
        )
        user.password = data.get('password', '123456')
        
        db.session.add(user)
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '用户创建成功', 'user_id': user.id}), 201
        
        flash('用户创建成功', 'success')
        return redirect(url_for('auth.list_users'))
    
    departments = Department.query.all()
    return render_template('auth/user_form.html', departments=departments, user=None)

@auth.route('/users/<int:user_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'hr')
def edit_user(user_id):
    user = User.query.get_or_404(user_id)
    
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        existing_user = User.query.filter_by(username=data['username']).first()
        if existing_user and existing_user.id != user_id:
            if request.is_json:
                return jsonify({'error': '用户名已存在'}), 400
            flash('用户名已存在', 'danger')
            return redirect(url_for('auth.edit_user', user_id=user_id))
        
        existing_email = User.query.filter_by(email=data['email']).first()
        if existing_email and existing_email.id != user_id:
            if request.is_json:
                return jsonify({'error': '邮箱已存在'}), 400
            flash('邮箱已存在', 'danger')
            return redirect(url_for('auth.edit_user', user_id=user_id))
        
        user.username = data['username']
        user.email = data['email']
        user.name = data['name']
        user.phone = data.get('phone')
        user.gender = data.get('gender')
        user.position = data.get('position')
        user.job_level = int(data.get('job_level', 1))
        user.department_id = data.get('department_id', type=int) if data.get('department_id') else None
        user.is_active = data.get('is_active', True)
        user.is_admin = data.get('is_admin', False)
        user.is_hr = data.get('is_hr', False)
        user.is_manager = data.get('is_manager', False)
        
        if data.get('join_date'):
            user.join_date = datetime.strptime(data['join_date'], '%Y-%m-%d').date()
        
        password = data.get('password')
        if password:
            user.password = password
        
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '用户信息已更新'})
        
        flash('用户信息已更新', 'success')
        return redirect(url_for('auth.list_users'))
    
    departments = Department.query.all()
    return render_template('auth/user_form.html', departments=departments, user=user)

@auth.route('/users/<int:user_id>/toggle-active', methods=['POST'])
@login_required
@role_required('admin')
def toggle_user_active(user_id):
    user = User.query.get_or_404(user_id)
    
    if user.is_admin:
        if request.is_json:
            return jsonify({'error': '不能禁用管理员账户'}), 400
        flash('不能禁用管理员账户', 'danger')
        return redirect(url_for('auth.list_users'))
    
    user.is_active = not user.is_active
    db.session.commit()
    
    if request.is_json:
        return jsonify({
            'success': True, 
            'message': f'用户已{"启用" if user.is_active else "禁用"}',
            'is_active': user.is_active
        })
    
    flash(f'用户已{"启用" if user.is_active else "禁用"}', 'success')
    return redirect(url_for('auth.list_users'))

@auth.route('/departments')
@login_required
@role_required('admin', 'hr')
def list_departments():
    departments = Department.query.all()
    
    if request.is_json:
        return jsonify({
            'departments': [{
                'id': d.id,
                'name': d.name,
                'description': d.description,
                'manager': d.manager.name if d.manager else None,
                'employee_count': d.users.count()
            } for d in departments]
        })
    
    return render_template('auth/departments.html', departments=departments)

@auth.route('/departments/create', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def create_department():
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        if Department.query.filter_by(name=data['name']).first():
            if request.is_json:
                return jsonify({'error': '部门名称已存在'}), 400
            flash('部门名称已存在', 'danger')
            return redirect(url_for('auth.create_department'))
        
        dept = Department(
            name=data['name'],
            description=data.get('description'),
            manager_id=data.get('manager_id', type=int) if data.get('manager_id') else None
        )
        
        db.session.add(dept)
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '部门创建成功', 'department_id': dept.id}), 201
        
        flash('部门创建成功', 'success')
        return redirect(url_for('auth.list_departments'))
    
    managers = User.query.filter_by(is_manager=True).all()
    return render_template('auth/department_form.html', department=None, managers=managers)

@auth.route('/departments/<int:dept_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def edit_department(dept_id):
    dept = Department.query.get_or_404(dept_id)
    
    if request.method == 'POST':
        data = request.form if request.form else request.json
        
        existing = Department.query.filter_by(name=data['name']).first()
        if existing and existing.id != dept_id:
            if request.is_json:
                return jsonify({'error': '部门名称已存在'}), 400
            flash('部门名称已存在', 'danger')
            return redirect(url_for('auth.edit_department', dept_id=dept_id))
        
        dept.name = data['name']
        dept.description = data.get('description')
        dept.manager_id = data.get('manager_id', type=int) if data.get('manager_id') else None
        
        db.session.commit()
        
        if request.is_json:
            return jsonify({'success': True, 'message': '部门信息已更新'})
        
        flash('部门信息已更新', 'success')
        return redirect(url_for('auth.list_departments'))
    
    managers = User.query.filter_by(is_manager=True).all()
    return render_template('auth/department_form.html', department=dept, managers=managers)
