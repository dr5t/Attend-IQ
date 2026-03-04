from app import create_app

app = create_app()

print("Testing routes...")
with app.test_client() as client:
    
    try:
        resp = client.get('/student/login')
        print(f"GET /student/login: {resp.status_code}")
        print(f"Content-Length: {len(resp.data)}")
        print(f"Preview: {resp.data[:100]}")
    except Exception as e:
        print(f"GET /student/login FAILED: {e}")


    try:
        resp = client.get('/login?role=staff')
        print(f"GET /login?role=staff: {resp.status_code}")
        print(f"Content-Length: {len(resp.data)}")
        print(f"Preview: {resp.data[:100]}")
    except Exception as e:
        print(f"GET /login?role=staff FAILED: {e}")

   
    try:
        resp = client.get('/login?role=admin')
        print(f"GET /login?role=admin: {resp.status_code}")
        print(f"Content-Length: {len(resp.data)}")
        print(f"Preview: {resp.data[:100]}")
    except Exception as e:
        print(f"GET /login?role=admin FAILED: {e}")
