"""Render entry point: gunicorn oauth_entry:app"""
from server import app, db
from oauth_routes import register_oauth

register_oauth(app, db)
