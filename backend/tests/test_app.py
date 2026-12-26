from app import create_app


def test_health_endpoint(tmp_path):
    app = create_app({'TESTING': True, 'DATABASE_PATH': str(tmp_path / 'test.db'),
                      'FRONTEND_ORIGIN': 'http://localhost:5173'})
    client = app.test_client()
    response = client.get('/')
    assert response.status_code == 200
    assert response.get_json()['status'] == 'running'
