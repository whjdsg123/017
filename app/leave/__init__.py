from flask import Blueprint

leave = Blueprint('leave', __name__)

from app.leave import views
