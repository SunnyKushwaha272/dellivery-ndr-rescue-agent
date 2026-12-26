from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from config import Config
from database.db import init_db, close_db
from routes.eval_routes import eval_bp
from routes.ops_routes import ops_bp
from routes.webhook_routes import webhook_bp
from routes.chat_routes import chat_bp


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    CORS(app, resources={r'/api/*': {'origins': [app.config['FRONTEND_ORIGIN'], 'http://127.0.0.1:5173']}})
    app.teardown_appcontext(close_db)

    with app.app_context():
        init_db()

    app.register_blueprint(eval_bp)
    app.register_blueprint(ops_bp)
    app.register_blueprint(webhook_bp)
    app.register_blueprint(chat_bp)

    @app.errorhandler(Exception)
    def on_error(exc):
        if isinstance(exc, HTTPException):
            return exc
        app.logger.error('Unhandled %s', type(exc).__name__)
        return jsonify({'error': 'Server error. Please try again.'}), 500

    @app.get('/')
    def health():
        return jsonify({'name': 'Dellivery AI Delivery Recovery Agent', 'status': 'running'})

    @app.get('/api/health')
    def api_health():
        return jsonify({'status': 'ok'})

    return app

app = create_app()

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=True)
