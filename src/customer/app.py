"""Run from the repository root: flask --app src.customer.app run."""

import hmac
import os
import secrets
from datetime import timedelta
from uuid import UUID, uuid4

from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.flask_client import OAuth
from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
import psycopg
from requests.exceptions import RequestException

from . import db


def create_app(test_config=None):
    load_dotenv(db.ROOT / '.env')
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get('CUSTOMER_SECRET_KEY'),
        SESSION_COOKIE_NAME='panda_customer',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('CUSTOMER_SECURE_COOKIE', 'false').lower() == 'true',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
        MAX_CONTENT_LENGTH=32768,
        GOOGLE_CLIENT_ID=os.environ.get('GOOGLE_CLIENT_ID'),
        GOOGLE_CLIENT_SECRET=os.environ.get('GOOGLE_CLIENT_SECRET'),
        GOOGLE_REDIRECT_URI=os.environ.get('GOOGLE_REDIRECT_URI'),
    )
    if test_config:
        app.config.update(test_config)
    if not app.secret_key or '<' in app.secret_key:
        raise RuntimeError('Set CUSTOMER_SECRET_KEY to a persistent random secret in .env.')
    oauth = OAuth(app)
    oauth.register('google', server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
                   client_kwargs={'scope': 'openid email profile', 'code_challenge_method': 'S256'})

    @app.before_request
    def protect_session():
        session.permanent = True
        session.setdefault('csrf', secrets.token_urlsafe(32))
        session.setdefault('browser_key', str(uuid4()))
        if request.method == 'POST':
            supplied = request.headers.get('X-CSRF-Token') or request.form.get('csrf', '')
            if not hmac.compare_digest(session['csrf'], supplied):
                return jsonify(error='Your session expired. Reload the page and try again.'), 403

    @app.after_request
    def security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; img-src 'self'; style-src 'self'; script-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if request.path.startswith('/api') or request.path.startswith('/auth') or request.path == '/':
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.errorhandler(db.OrderError)
    def invalid_order(error):
        return jsonify(error=str(error)), 409

    def database_error(error):
        app.logger.error('Customer database operation failed: %s', type(error).__name__)
        return jsonify(error='The ordering service is unavailable. Please try again shortly.'), 503

    app.register_error_handler(psycopg.Error, database_error)
    app.register_error_handler(RuntimeError, database_error)

    @app.get('/')
    def index():
        return render_template('index.html', csrf=session['csrf'],
                               google_enabled=bool(app.config['GOOGLE_CLIENT_ID'] and app.config['GOOGLE_CLIENT_SECRET']))

    @app.get('/images/<path:filename>')
    def image(filename):
        return send_from_directory(db.IMAGES, filename, max_age=86400)

    @app.get('/api/menu')
    def menu():
        return jsonify(items=db.read_menu())

    @app.get('/api/session')
    def identity():
        customer = db.account(session['customer_id']) if session.get('customer_id') else None
        if session.get('customer_id') and not customer:
            session.pop('customer_id')
        return jsonify(customer=customer, guest=bool(session.get('guest')), csrf=session['csrf'])

    @app.post('/auth/guest')
    def guest():
        session.pop('customer_id', None)
        session['guest'] = True
        return jsonify(ok=True)

    @app.post('/auth/logout')
    def logout():
        # Keep browser_key so a timed-out checkout can still be recovered after signing out.
        session.pop('customer_id', None)
        session.pop('guest', None)
        return jsonify(ok=True)

    @app.get('/auth/google')
    def login():
        if not app.config['GOOGLE_CLIENT_ID'] or not app.config['GOOGLE_CLIENT_SECRET']:
            return redirect(url_for('index', auth_error='unconfigured'))
        callback = app.config['GOOGLE_REDIRECT_URI'] or url_for('callback', _external=True)
        return oauth.google.authorize_redirect(callback)

    @app.get('/auth/google/callback')
    def callback():
        try:
            token = oauth.google.authorize_access_token()
            info = token.get('userinfo')
            if not info or not info.get('sub') or info.get('email_verified') is not True:
                raise ValueError('Google identity is not verified.')
            customer_id = db.google_customer(info['sub'], info.get('name') or 'Panda customer')
        except (OAuthError, ValueError, RequestException):
            return redirect(url_for('index', auth_error='failed'))
        session.pop('guest', None)
        session['customer_id'] = customer_id
        return redirect(url_for('index'))

    def cart_body():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise db.OrderError('Invalid order request.')
        return body

    @app.post('/api/quote')
    def quote():
        body = cart_body()
        with db.connect() as conn:
            receipt, _ = db.validate_cart(conn, body.get('cart'))
        return jsonify(receipt)

    @app.get('/api/orders')
    def order_history():
        if not session.get('customer_id'):
            return jsonify(error='Log in to view your previous orders.'), 401
        return jsonify(orders=db.recent_orders(session['customer_id']))

    @app.post('/api/orders/<int:order_id>/reorder')
    def reorder(order_id):
        if not session.get('customer_id'):
            return jsonify(error='Log in to reorder a previous order.'), 401
        orders = db.recent_orders(session['customer_id'], order_id)
        if not orders:
            return jsonify(error='This order is not available in your recent orders.'), 404
        cart = [{key: line[key] for key in ('id', 'quantity', 'selections')}
                for line in orders[0]['receipt']['lines']]
        with db.connect() as conn:
            receipt, _ = db.validate_cart(conn, cart)
        return jsonify(cart=cart, quote=receipt)

    @app.post('/api/orders')
    def order():
        if not session.get('customer_id') and not session.get('guest'):
            return jsonify(error='Log in or continue as a guest before placing your order.'), 401
        body = cart_body()
        try:
            checkout_key = UUID(body.get('checkout_key', ''))
        except (ValueError, TypeError, AttributeError):
            raise db.OrderError('Invalid checkout request. Please reload and try again.')
        receipt = db.checkout(body.get('cart'), session.get('customer_id'), checkout_key,
                              UUID(session['browser_key']), body.get('expected_total'))
        return jsonify(receipt), 201

    return app
