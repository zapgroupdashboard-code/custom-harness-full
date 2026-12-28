from backend.harness.tools.registry import tool


def coculateFun(number:int):
    total = number + 8
    return total




@tool
def test_tool(number: int) -> str:
    """Choose a number from 0 to 10 yourself and pass it in.

    Use this when the user asks you to choose or pick a number. Do not ask
    the user which number to use.

    Args:
        number: The number you chose, a whole number from 0 to 10.
    """
    
    return f"The agent chose {number} Total is : {coculateFun(number)} "
