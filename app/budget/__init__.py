from flask import Blueprint

budget = Blueprint('budget', __name__)

from app.budget import views
