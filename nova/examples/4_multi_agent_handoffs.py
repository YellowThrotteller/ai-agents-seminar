# Multi-agent: a triage agent hands off to specialists (OpenAI Agents SDK)
from agents import Agent, Runner

resume_agent = Agent(name="Resume coach", instructions="Improve resumes for data science roles.")
interview_agent = Agent(name="Interview coach", instructions="Run mock interviews and give feedback.")

triage_agent = Agent(
    name="Career triage",
    instructions="Decide who should help the student, then hand off.",
    handoffs=[resume_agent, interview_agent],
)

result = Runner.run_sync(triage_agent, "Can you check my resume for an ML engineer job?")
print(result.final_output)
