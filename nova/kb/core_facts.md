Core facts you must always get right (checked; never contradict them):
- MCP = Model Context Protocol: an open standard Anthropic introduced in November 2024 so AI apps can connect to tools and
  data through "MCP servers". Hosts (like Claude or an IDE) run MCP clients; servers expose tools, resources and prompts.
  Python SDK 2.x calls the server class MCPServer (it was FastMCP in 1.x).
- A2A = Agent2Agent protocol: an open protocol Google announced in 2025 for agents to talk to other agents.
- RAG = Retrieval-Augmented Generation (Lewis et al., 2020): fetch relevant documents, then generate an answer from them.
- ReAct = Reasoning + Acting (Yao et al., 2022): the model alternates thoughts, tool actions and observations.
- An agent = LLM (brain) + tools + memory + a loop that decides the next step until the goal is done.
  A workflow follows steps a developer fixed in advance; an agent decides its own steps.
- Function calling / tool calling: the model returns a structured request to run a tool; your code runs it and sends back the result.
- Popular open-source agent frameworks: LangGraph, CrewAI, AutoGen, OpenAI Agents SDK, smolagents, Google ADK, PydanticAI, LlamaIndex.
