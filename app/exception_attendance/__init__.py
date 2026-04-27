from flask import Blueprint

exception_attendance = Blueprint('exception_attendance', __name__)

from app.exception_attendance import views
