"""Render entry point: gunicorn oauth_entry:app"""
from server import app, db, login_required
from oauth_routes import register_oauth
from push_routes import register_push
from terms_routes import register_terms

register_oauth(app, db)
register_push(app, db, login_required)
register_terms(app, db, login_required)
