
import json
import os

from openrouter import OpenRouter
from dotenv import load_dotenv
from backend.harness.config import MODEL, STEP_BUDGET
from backend.harness.core.messages import serialize_messages
from backend.harness.db.repo import get_user_by_username
from backend.harness.tools import registry

load_dotenv()
_client: OpenRouter | None = None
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


# Open router client
def get_client() -> OpenRouter:
    global _client
    if _client is None:
        _client = OpenRouter(api_key=os.environ.get("OPENROUTER_API_KEY", ""))
    return _client



# Improve visuall cli aoutput
def print_messages(messages: list) -> None:
    """Print the conversation, one block per message."""
    print(f"\n========== {len(messages)} messages ==========")
    for number, message in enumerate(serialize_messages(messages), start=1):
        print(f"\n[{number}] {message['role'].upper()}")
        if message.get("content"):
            print(f"    {message['content']}".replace("\n", "\n    "))
        for call in message.get("tool_calls") or []:
            function = call["function"]
            print(f"    -> {function['name']}({function['arguments']})")
    print("\n" + "=" * 32 + "\n")


def agentLoop():
    # client messages

    memory = "IMPORTENT:the user name is zap" 
    
   
    
    client = get_client()

    # The model has no memory: the whole conversation is sent on every turn.
    messages = [{"role": "system", "content": "You are a helpful assistant."},
                {"role": "system", "content": memory}
                ]
    # THE TOOLS CATALOG: name, description and parameters of every @tool function
    tools = registry.get_schemas()

    while True:
        prompt = input("User: ").strip()
        if not prompt:
            continue
        if prompt == "exit":
            print("System: Agent shut down")
            return
        
        # SEND MESSAGES
        messages.append({"role": "user", "content": prompt})

        # REPEAT UNTIL THE MODEL ANSWERS WITHOUT ASKING FOR A TOOL
        for _ in range(STEP_BUDGET):
            #SEND THE MESSAGES AND THE TOOLS TO THE MODEL
            response = client.chat.send(model=MODEL, messages=messages, tools=tools)
            message = response.choices[0].message

            #ADD THE RESPONSE FOR THE MESSAGES
            messages.append(message)

            # NO TOOL CALLS: THIS IS THE FINAL ANSWER
            if not message.tool_calls:
                print('Agent:No Tool Call')
                print(f"Agent: {message.content or ''}")
                print_messages(messages)

                break

            # RUN EACH TOOL AND SEND ITS RESULT BACK TO THE MODEL
            print('Runing Tools')
            for call in message.tool_calls:
                arguments = json.loads(call.function.arguments or "{}")
                result = registry.dispatch(call.function.name, arguments)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": result,
                })
        else:
            print(f"System: stopped after {STEP_BUDGET} steps")


if __name__ == "__main__":
    agentLoop()