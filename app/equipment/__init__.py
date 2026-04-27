from flask import Blueprint

equipment = Blueprint('equipment', __name__)

from app.equipment import views
