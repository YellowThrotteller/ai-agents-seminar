# The whole idea of an agent, in 10 lines (pseudo-code)
goal = "Find tomorrow's weather in Chennai and tell me if I need an umbrella"
memory = [goal]
while True:
    decision = llm.decide(memory, tools)        # brain: what should I do next?
    if decision.is_final_answer:
        print(decision.answer); break           # goal reached: stop the loop
    result = tools[decision.tool](**decision.args)   # act: use a tool
    memory.append(result)                       # remember what happened, then loop again
