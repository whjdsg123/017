from flask import Blueprint

overtime = Blueprint('overtime', __name__)

from app.overtime import views
