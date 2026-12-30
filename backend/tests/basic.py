
from backend.harness.db.repo import get_user_by_username
import requests

# {'name': 'alice', 'role': 'admin'}

def check_input():
    text = input("Type 'prompt': ")
    if text == "prompt":
        print("ok")
    else:
        print(f"got {text!r}, expected 'prompt'")



def testDb():
    user = get_user_by_username("admin")
    if user is None:
        print("user not found")
    else:
        print(user.id)

def basicApiRequest():
    headers = {"Authorization": "Bearer YOUR_TOKEN"}
    payload = {"name": "alice", "role": "admin"}
    resp = requests.post("https://httpbingo.org/post", json=payload, timeout=10)
    resp.raise_for_status()
    print(resp.json()["json"])  




if __name__ == "__main__":
    basicApiRequest()