

from backend.harness.db.repo import get_user_by_username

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




if __name__ == "__main__":
    testDb()