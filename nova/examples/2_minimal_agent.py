# A real agent with one tool, running on a free local model (Ollama)
import ollama
from datetime import datetime

def get_time(city: str) -> str:
    """Tool: the current time (this demo ignores the city)."""
    return datetime.now().strftime("%I:%M %p")

tools = {"get_time": get_time}
messages = [{"role": "user", "content": "What time is it in Chennai?"}]

while True:
    reply = ollama.chat(model="gpt-oss:20b", messages=messages, tools=[get_time]).message
    messages.append(reply)
    if not reply.tool_calls:                      # no tool needed: this is the answer
        print(reply.content)
        break
    for call in reply.tool_calls:                 # the model chose a tool: run it
        result = tools[call.function.name](**call.function.arguments)
        messages.append({"role": "tool", "tool_name": call.function.name, "content": result})
